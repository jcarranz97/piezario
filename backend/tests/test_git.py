"""The git client against a real local repository."""

import subprocess
from pathlib import Path

import pytest

from app.sources import git
from app.sources.exceptions import (
    BranchNotFoundError,
    CloneLimitError,
    RepoUrlInvalidError,
)


@pytest.fixture
def remote(tmp_path: Path) -> str:
    work = tmp_path / "origin"
    work.mkdir()

    def run(*args: str) -> None:
        subprocess.run(  # noqa: S603 — fixed argv
            ["git", *args],  # noqa: S607
            cwd=work,
            check=True,
            capture_output=True,
        )

    run("init", "-q", "-b", "main")
    (work / "README.md").write_text("hello")
    (work / "big.bin").write_bytes(b"\x00" * 300_000)
    run("add", ".")
    run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
    return f"file://{work}"


def test_parse_repo_url_forms():
    for url in (
        "https://github.com/owner/repo",
        "https://github.com/owner/repo.git",
        "https://www.github.com/owner/repo/",
        "git@github.com:owner/repo.git",
        "github.com/owner/repo",
    ):
        assert git.parse_repo_url(url) == (
            "https://github.com/owner/repo.git",
            "owner/repo",
        )
    for url in (
        "https://gitlab.com/a/b",
        "https://github.com/a",
        "file:///etc",
        "https://github.com/a/b/c",
    ):
        with pytest.raises(RepoUrlInvalidError):
            git.parse_repo_url(url)


def test_clone_and_ls_remote(remote: str, tmp_path: Path):
    sha = git.ls_remote(remote, "main", None)
    dest = tmp_path / "clone"
    assert git.clone(remote, "main", None, dest, max_bytes=10**7, timeout=60) == sha
    assert (dest / "README.md").read_text() == "hello"
    with pytest.raises(BranchNotFoundError):
        git.ls_remote(remote, "nope", None)
    with pytest.raises(BranchNotFoundError):
        git.clone(remote, "nope", None, tmp_path / "other", max_bytes=10**7, timeout=60)


def test_clone_size_cap(remote: str, tmp_path: Path):
    with pytest.raises(CloneLimitError) as caught:
        git.clone(remote, "main", None, tmp_path / "c", max_bytes=100_000, timeout=60)
    assert caught.value.error_code == "CLONE_TOO_LARGE"


def test_the_token_never_reaches_argv_or_errors(remote: str, monkeypatch):
    seen: list[list[str]] = []
    real = git.subprocess.run

    def spy(args, **kwargs):
        seen.append(list(args))
        return real(args, **kwargs)

    monkeypatch.setattr(git.subprocess, "run", spy)
    with pytest.raises(BranchNotFoundError) as caught:
        git.ls_remote(remote, "nope", "ghp_supersecret")
    assert all("ghp_supersecret" not in " ".join(a) for a in seen)
    assert "ghp_supersecret" not in caught.value.message
