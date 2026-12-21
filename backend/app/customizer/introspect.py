"""Reading a generator's form from its click command (FR-272).

Introspection imports the script, which executes it, so it runs in the
same sandbox as a generation. It is redone whenever what it depends on
changes — the project's files, the ``customize:`` block, the declared
inputs or the runtime — and its result is stored on the project, so a
page never waits on it. A script that fails leaves the project
downloadable and the reason on ``customize_error`` (FR-280).
"""

import hashlib
import json
import logging
import re
import uuid

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app import storage
from app.config import settings
from app.customizer import rundir
from app.customizer.runner import Command, RunnerError, get_runner
from app.jobs import service as jobs
from app.jobs.models import Job, JobStatus
from app.models import utcnow
from app.projects.models import Project

logger = logging.getLogger("piezario.customizer")

MARKER = "PIEZARIO-SCHEMA "
BATCH = 5


FREECAD = re.compile(rb"^\s*(import|from)\s+FreeCAD\b", re.MULTILINE)
BUILD123D = re.compile(rb"^\s*(import|from)\s+build123d\b", re.MULTILINE)
FREECAD_RUNTIME = "freecad"
# Script hashes -> whether they drive FreeCAD; a project's scripts are
# read again only when one of them changes.
_drives_freecad: dict[tuple[str, ...], bool] = {}


def _uses_freecad(db: Session, project: Project) -> bool:
    scripts = [
        f for f in rundir.project_files(db, project) if f.rel_path.endswith(".py")
    ]
    key = tuple(sorted(f.content_hash for f in scripts))
    if key not in _drives_freecad:
        freecad = build123d = False
        for f in scripts:
            with storage.open_blob(f.storage_key) as handle:
                text = handle.read(2 * 1024 * 1024)
            freecad = freecad or bool(FREECAD.search(text))
            build123d = build123d or bool(BUILD123D.search(text))
        # build123d scripts may still shell out to freecadcmd for an
        # optional export; their geometry needs the default image.
        _drives_freecad[key] = freecad and not build123d
    return _drives_freecad[key]


def runtime_of(db: Session, project: Project) -> str:
    """The runtime the README names, else the one its scripts need (FR-275).

    A project whose scripts import FreeCAD, and none build123d, runs in
    the FreeCAD image; everything else in the default one.
    """
    name = (project.customize or {}).get("runtime")
    if name:
        return str(name)
    if _uses_freecad(db, project):
        return FREECAD_RUNTIME
    return settings.CUSTOMIZER_DEFAULT_RUNTIME


def script_of(project: Project) -> str | None:
    """The generator script, relative to the project."""
    name = (project.customize or {}).get("script")
    return str(name).strip() if name else None


def revision(db: Session, project: Project) -> str:
    """What the stored schema depends on, as one hash."""
    files = rundir.project_files(db, project)
    inputs, missing = rundir.resolve_inputs(db, project)
    runtime = runtime_of(db, project)
    data = {
        "files": [(f.rel_path, f.content_hash) for f in files],
        "inputs": [(i.rel, i.content_hash) for i in inputs],
        "missing": missing,
        "customize": project.customize,
        "runtime": runtime,
        "image": settings.CUSTOMIZER_RUNTIMES.get(runtime, ""),
        "runner": settings.CUSTOMIZER_RUNNER,
    }
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, default=str).encode()
    ).hexdigest()


def _candidates(db: Session) -> list[Project]:
    return list(
        db.scalars(
            select(Project)
            # JSONB keeps a missing block as JSON null, not SQL NULL.
            .where(Project.active, func.jsonb_typeof(Project.customize) == "object")
            .order_by(Project.path)
        )
    )


def pending(db: Session) -> list[Project]:
    """Customizable projects whose stored schema is out of date."""
    if settings.CUSTOMIZER_RUNNER == "off":
        return []
    return [p for p in _candidates(db) if p.customize_rev != revision(db, p)]


def queue_if_pending(db: Session) -> bool:
    """Queue an introspection job if one is due and none waits. Commits."""
    queued = db.scalar(
        select(
            exists().where(
                Job.kind == jobs.INTROSPECT_CUSTOMIZERS,
                Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
            )
        )
    )
    due = not queued and bool(pending(db))
    if due:
        jobs.enqueue(db, jobs.INTROSPECT_CUSTOMIZERS, {})
    db.commit()
    return due


def parse(log: str) -> dict[str, object]:
    """The marked result line, or an error describing what came back."""
    lines = [ln for ln in log.splitlines() if ln.startswith(MARKER)]
    if not lines:
        tail = log.strip().splitlines()[-1:] or ["no output"]
        return {"error": f"The script printed no form: {tail[0][:300]}"}
    try:
        data = json.loads(lines[-1][len(MARKER) :])
    except json.JSONDecodeError:
        return {"error": "The form description could not be read."}
    return data if isinstance(data, dict) else {"error": "Unexpected form description."}  # pyright: ignore[reportUnknownVariableType]


def introspect(db: Session, project: Project) -> None:
    """Read the project's form in the sandbox and store it. No commit."""
    rev = revision(db, project)
    script = script_of(project)
    files = rundir.project_files(db, project)
    inputs, missing = rundir.resolve_inputs(db, project)
    error: str | None = None
    schema: dict[str, object] | None = None
    if not script:
        error = "customize: names no script."
    elif not any(f.rel_path == script for f in files):
        error = f"The script {script} is not in the project."
    else:
        run_id = uuid.uuid4()
        placed = [
            rundir.Placed(
                f"{rundir.workdir(project)}/{f.rel_path}", f.storage_key, f.content_hash
            )
            for f in files
        ]
        root = rundir.assemble(run_id, placed + inputs)
        try:
            outcome = get_runner().run(
                root,
                Command(
                    run_id=str(run_id),
                    runtime=runtime_of(db, project),
                    workdir=rundir.workdir(project),
                    script=script,
                    describe=True,
                ),
            )
        except RunnerError as exc:
            outcome = None
            error = str(exc)
        finally:
            rundir.remove(run_id)
        if outcome is not None:
            if outcome.timed_out:
                error = "Reading the form took too long and was stopped."
            else:
                result = parse(outcome.log)
                if "error" in result:
                    error = str(result["error"])[:2000]
                else:
                    schema = result
    if missing and error is None:
        error = "Missing inputs: " + ", ".join(missing)
    project.customize_schema = schema
    project.customize_error = error
    project.customize_rev = rev
    project.customize_checked_at = utcnow()


def run_batch(db: Session) -> int:
    """Introspect a few out-of-date projects; queue more if any remain."""
    todo = pending(db)[:BATCH]
    for project in todo:
        logger.info("introspecting %s", project.path)
        introspect(db, project)
        db.commit()
    if len(todo) == BATCH:
        queue_if_pending(db)
    return len(todo)
