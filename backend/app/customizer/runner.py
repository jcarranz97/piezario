"""Running a generator or its introspection in a sandbox (NFR-011).

A run sees one directory, ``MEDIA_ROOT/runs/<id>``, mounted at the same
relative layout wherever it runs, and every path in its argv is relative
to its working directory inside it. Two backends:

- ``KubernetesRunner`` starts a Job per run in the worker's namespace:
  the runtime image, no service account token, an unprivileged user, a
  read-only root filesystem, no capabilities, CPU, memory and time
  limits, and (from the chart) a NetworkPolicy denying all traffic.
- ``ProcessRunner`` runs the same command as a subprocess of the worker
  under the worker's own Python. It isolates nothing; it exists for the
  tests and docker compose.
"""

import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.config import settings

DESCRIBE_IN_IMAGE = "/opt/piezario/describe.py"
DESCRIBE_LOCAL = Path(__file__).with_name("describe.py")
LOG_TAIL = 20_000
# The file store's owner: what a run writes, the worker must be able to
# remove. The mount, not the uid, is what confines a run to its folder.
SANDBOX_UID = 10001


class RunnerError(RuntimeError):
    """The sandbox could not run the command at all."""


@dataclass(frozen=True)
class Command:
    """What to run: ``python <script> <args…>`` or the introspection."""

    run_id: str
    runtime: str
    workdir: str  # relative to the run directory
    script: str  # relative to workdir
    args: list[str] = field(default_factory=list[str])
    describe: bool = False


@dataclass(frozen=True)
class Outcome:
    """How it ended."""

    exit_code: int | None
    log: str
    timed_out: bool = False


# Called while a run goes: its stage ("starting", "generating") and the
# output so far. Lets the page show what the script is doing.
Progress = Callable[[str, str], None]


def _quiet(_stage: str, _log: str) -> None:
    return None


class Runner(Protocol):
    """Runs one command against an assembled run directory."""

    def run(self, root: Path, command: Command, progress: Progress = _quiet) -> Outcome:
        """Run and wait; ``root`` is ``MEDIA_ROOT/runs/<id>``."""
        ...


def runs_root() -> Path:
    """Where run directories are assembled, inside the file store."""
    return Path(settings.MEDIA_ROOT).resolve() / "runs"


def _tail(text: str) -> str:
    return text[-LOG_TAIL:]


class ProcessRunner:
    """A subprocess of the worker. No isolation: tests and compose only."""

    def run(
        self,
        root: Path,
        command: Command,
        progress: Progress = _quiet,
    ) -> Outcome:
        """Run under the worker's Python with the run's time limit."""
        progress("generating", "")
        argv = [sys.executable]
        argv += (
            [str(DESCRIBE_LOCAL), command.script]
            if command.describe
            else [command.script, *command.args]
        )
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(root),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
        }
        try:
            done = subprocess.run(  # noqa: S603 — argv is built, never a shell
                argv,
                cwd=root / command.workdir,
                env=env,
                capture_output=True,
                text=True,
                timeout=settings.CUSTOMIZER_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout if isinstance(exc.stdout, str) else ""
            return Outcome(None, _tail(out), timed_out=True)
        return Outcome(done.returncode, _tail(done.stdout + done.stderr))


class KubernetesRunner:
    """One Job per run, in the worker's namespace (NFR-011)."""

    TOKEN = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
    CA = Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")
    NS = Path("/var/run/secrets/kubernetes.io/serviceaccount/namespace")
    POLL_SECONDS = 2.0

    def __init__(self) -> None:
        """Talk to the API server with the worker's service account."""
        host = os.environ.get("KUBERNETES_SERVICE_HOST")
        port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
        if not host or not self.TOKEN.exists():
            msg = "The kubernetes runner only works inside the cluster."
            raise RunnerError(msg)
        self.namespace = settings.CUSTOMIZER_NAMESPACE or self.NS.read_text().strip()
        self.client = httpx.Client(
            base_url=f"https://{host}:{port}",
            verify=str(self.CA),
            headers={"Authorization": f"Bearer {self.TOKEN.read_text().strip()}"},
            timeout=30,
        )

    def _job(self, command: Command) -> dict[str, Any]:
        image = settings.CUSTOMIZER_RUNTIMES.get(command.runtime)
        if not image:
            msg = f"No image is configured for the runtime {command.runtime!r}."
            raise RunnerError(msg)
        args = (
            ["python", DESCRIBE_IN_IMAGE, command.script]
            if command.describe
            else ["python", command.script, *command.args]
        )
        sub = "/".join(
            p for p in (settings.CUSTOMIZER_FILES_SUBPATH, "runs", command.run_id) if p
        )
        name = f"piezario-run-{command.run_id[:8]}-{int(time.time()) % 100000}"
        return {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {
                "name": name,
                "labels": {"app": "piezario-customizer", "run": command.run_id},
            },
            "spec": {
                "backoffLimit": 0,
                "activeDeadlineSeconds": settings.CUSTOMIZER_TIMEOUT_SECONDS,
                "ttlSecondsAfterFinished": 600,
                "template": {
                    "metadata": {"labels": {"app": "piezario-customizer"}},
                    "spec": {
                        "restartPolicy": "Never",
                        "automountServiceAccountToken": False,
                        "enableServiceLinks": False,
                        "securityContext": {
                            "runAsNonRoot": True,
                            "runAsUser": SANDBOX_UID,
                            "runAsGroup": SANDBOX_UID,
                            "fsGroup": SANDBOX_UID,
                            "seccompProfile": {"type": "RuntimeDefault"},
                        },
                        "containers": [
                            {
                                "name": "run",
                                "image": image,
                                "args": args,
                                "workingDir": f"/run/{command.workdir}".rstrip("/"),
                                "resources": {
                                    "limits": {
                                        "cpu": settings.CUSTOMIZER_CPU,
                                        "memory": settings.CUSTOMIZER_MEMORY,
                                        "ephemeral-storage": "1Gi",
                                    },
                                    "requests": {"cpu": "100m", "memory": "256Mi"},
                                },
                                "securityContext": {
                                    "readOnlyRootFilesystem": True,
                                    "allowPrivilegeEscalation": False,
                                    "capabilities": {"drop": ["ALL"]},
                                },
                                "volumeMounts": [
                                    {
                                        "name": "files",
                                        "mountPath": "/run",
                                        "subPath": sub,
                                    },
                                    {"name": "tmp", "mountPath": "/tmp"},  # noqa: S108
                                ],
                            }
                        ],
                        "volumes": [
                            {
                                "name": "files",
                                "persistentVolumeClaim": {
                                    "claimName": settings.CUSTOMIZER_FILES_CLAIM
                                },
                            },
                            {"name": "tmp", "emptyDir": {"sizeLimit": "512Mi"}},
                        ],
                    },
                },
            },
        }

    def _pod(self, job: str) -> tuple[str | None, str]:
        """The Job's pod name and phase, if it has one yet."""
        pods = self.client.get(
            f"/api/v1/namespaces/{self.namespace}/pods",
            params={"labelSelector": f"job-name={job}"},
        ).json()
        items = pods.get("items") or []
        if not items:
            return None, "Pending"
        return items[0]["metadata"]["name"], items[0].get("status", {}).get(
            "phase", "Pending"
        )

    def _log(self, job: str, pod: str | None = None) -> str:
        pod = pod or self._pod(job)[0]
        if pod is None:
            return ""
        r = self.client.get(
            f"/api/v1/namespaces/{self.namespace}/pods/{pod}/log",
            params={"tailLines": 200},
        )
        return r.text[-LOG_TAIL:] if r.status_code == httpx.codes.OK else ""

    def run(
        self,
        root: Path,  # noqa: ARG002 — mounted from the claim, not passed
        command: Command,
        progress: Progress = _quiet,
    ) -> Outcome:
        """Create the Job, wait for it, read its log, delete it."""
        base = f"/apis/batch/v1/namespaces/{self.namespace}/jobs"
        created = self.client.post(base, json=self._job(command))
        if created.status_code >= httpx.codes.BAD_REQUEST:
            msg = f"The sandbox refused the run: {created.text[:500]}"
            raise RunnerError(msg)
        name = created.json()["metadata"]["name"]
        deadline = time.monotonic() + settings.CUSTOMIZER_TIMEOUT_SECONDS + 120
        try:
            while True:
                status = self.client.get(f"{base}/{name}").json().get("status", {})
                if status.get("succeeded"):
                    return Outcome(0, self._log(name))
                if status.get("failed"):
                    conditions = status.get("conditions") or []
                    timed_out = any(
                        c.get("reason") == "DeadlineExceeded" for c in conditions
                    )
                    return Outcome(1, self._log(name), timed_out=timed_out)
                if time.monotonic() > deadline:
                    return Outcome(None, self._log(name), timed_out=True)
                pod, phase = self._pod(name)
                if phase == "Running":
                    progress("generating", self._log(name, pod))
                else:
                    progress("starting", "")
                time.sleep(self.POLL_SECONDS)
        finally:
            self.client.delete(
                f"{base}/{name}", params={"propagationPolicy": "Background"}
            )


def get_runner() -> Runner:
    """The configured backend."""
    if settings.CUSTOMIZER_RUNNER == "kubernetes":
        return KubernetesRunner()
    if settings.CUSTOMIZER_RUNNER == "process":
        return ProcessRunner()
    msg = "The customizer is switched off on this server."
    raise RunnerError(msg)
