"""Talking to GitHub with the ``git`` binary (FR-040, NFR-010).

Every command runs:

* over HTTPS only (``file://`` is allowed for local test fixtures, which
  ``parse_repo_url`` never produces);
* with the host's git config, credential helpers and prompts disabled;
* with the token, when there is one, passed as an ``Authorization``
  header through ``GIT_CONFIG_*`` environment variables — never in the
  URL or the argument list, so a failed command cannot echo it (FR-205);
* with Git LFS smudging off, so large-file pointers stay pointers.

A clone is shallow at one branch, killed when it exceeds the byte cap or
the time limit, and its tree is input to the importer, never executed.
"""

import base64
import os
import re
import subprocess
import time
from pathlib import Path

from app.sources.exceptions import (
    BranchNotFoundError,
    CloneLimitError,
    RepoUnreachableError,
    RepoUrlInvalidError,
    SourceError,
    SourceTokenInvalidError,
    SourceTokenRequiredError,
)

_GITHUB = re.compile(
    r"^(?:https?://(?:www\.)?github\.com/|git@github\.com:|github\.com/)"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<repo>[A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$"
)
_LS_REMOTE_TIMEOUT = 30
_AUTH_PATTERNS = (
    "could not read username",
    "terminal prompts disabled",
    "authentication failed",
    "repository not found",
    "invalid username or password",
    "403",
    "401",
)
_NETWORK_PATTERNS = (
    "could not resolve host",
    "failed to connect",
    "connection timed out",
    "connection refused",
    "network is unreachable",
    "operation timed out",
)


def parse_repo_url(url: str) -> tuple[str, str]:
    """``(https_url, "owner/repo")`` for any common GitHub address form."""
    match = _GITHUB.match(url.strip())
    if not match or match.group("repo") in {".", ".."}:
        raise RepoUrlInvalidError
    full_name = f"{match.group('owner')}/{match.group('repo')}"
    return f"https://github.com/{full_name}.git", full_name


def _env(token: str | None) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": "/nonexistent",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "/bin/false",
        "SSH_ASKPASS": "/bin/false",
        "GIT_LFS_SKIP_SMUDGE": "1",
        "LC_ALL": "C",
    }
    settings = [("credential.helper", "")]
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        settings.append(("http.extraHeader", f"Authorization: Basic {basic}"))
    env["GIT_CONFIG_COUNT"] = str(len(settings))
    for i, (key, value) in enumerate(settings):
        env[f"GIT_CONFIG_KEY_{i}"] = key
        env[f"GIT_CONFIG_VALUE_{i}"] = value
    return env


def _protocol_args(url: str) -> list[str]:
    allowed = "file" if url.startswith("file://") else "https"
    return ["-c", "protocol.allow=never", "-c", f"protocol.{allowed}.allow=always"]


def _redact(text: str, token: str | None) -> str:
    return text.replace(token, "***") if token else text


def _classify(stderr: str, *, token: str | None, branch: str) -> SourceError:
    low = stderr.lower()
    if f"remote branch {branch.lower()} not found" in low:
        return BranchNotFoundError(branch)
    if any(p in low for p in _NETWORK_PATTERNS):
        return RepoUnreachableError(_first_line(_redact(stderr, token)))
    if any(p in low for p in _AUTH_PATTERNS):
        return SourceTokenInvalidError() if token else SourceTokenRequiredError()
    return RepoUnreachableError(_first_line(_redact(stderr, token)) or "git failed")


def _first_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    fatal = [line for line in lines if line.lower().startswith(("fatal", "error"))]
    return (fatal or lines or [""])[0][:300]


def ls_remote(url: str, branch: str, token: str | None) -> str:
    """The branch's head commit, proving the repository and token work."""
    try:
        result = subprocess.run(  # noqa: S603 — fixed argv, no shell
            ["git", *_protocol_args(url), "ls-remote", "--heads", url, branch],  # noqa: S607
            env=_env(token),
            capture_output=True,
            text=True,
            timeout=_LS_REMOTE_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RepoUnreachableError("GitHub did not answer in time.") from exc
    if result.returncode != 0:
        raise _classify(result.stderr, token=token, branch=branch)
    for line in result.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if ref == f"refs/heads/{branch}":
            return sha
    raise BranchNotFoundError(branch)


def _tree_bytes(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size  # noqa: PTH118
            except OSError:
                continue
    return total


def clone(  # noqa: PLR0913
    url: str,
    branch: str,
    token: str | None,
    dest: Path,
    *,
    max_bytes: int,
    timeout: int,
) -> str:
    """Shallow-clone one branch into ``dest``; return the commit SHA."""
    args = [
        "git",
        *_protocol_args(url),
        "clone",
        "--depth=1",
        "--single-branch",
        "--no-tags",
        f"--branch={branch}",
        "--",
        url,
        str(dest),
    ]
    started = time.monotonic()
    with subprocess.Popen(  # noqa: S603 — fixed argv, no shell
        args,
        env=_env(token),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    ) as proc:
        while proc.poll() is None:
            time.sleep(1)
            if time.monotonic() - started > timeout:
                proc.kill()
                raise CloneLimitError(
                    "CLONE_TIMEOUT",
                    f"The clone took longer than {timeout} seconds and was stopped.",
                )
            if dest.exists() and _tree_bytes(dest) > max_bytes:
                proc.kill()
                raise CloneLimitError(
                    "CLONE_TOO_LARGE",
                    f"The repository is larger than the {max_bytes // 1024**2} MB "
                    "limit and was not imported.",
                )
        stderr = proc.stderr.read() if proc.stderr else ""
    if proc.returncode != 0:
        raise _classify(stderr, token=token, branch=branch)
    if _tree_bytes(dest) > max_bytes:
        raise CloneLimitError(
            "CLONE_TOO_LARGE",
            f"The repository is larger than the {max_bytes // 1024**2} MB "
            "limit and was not imported.",
        )
    head = subprocess.run(  # noqa: S603
        ["git", "-C", str(dest), "rev-parse", "HEAD"],  # noqa: S607
        env=_env(None),
        capture_output=True,
        text=True,
        check=True,
    )
    return head.stdout.strip()
