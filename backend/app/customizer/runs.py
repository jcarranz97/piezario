"""Starting, running, caching and expiring generations (FR-276 to FR-280).

A run is queued as a job and polled, never awaited: generators take
seconds to minutes. Its cache key covers everything that decides the
output — the project revision the form was read at (files, inputs,
``customize:`` and runtime image), the catalog files the values name,
and the argv — so the same request twice costs nothing, and anything
that could change the result is a new run.
"""

import datetime as dt
import hashlib
import json
import logging
import uuid
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit
from app.catalogs.exceptions import CatalogNotFoundError
from app.changes import copies
from app.config import settings
from app.customizer import form as forms, introspect, rundir
from app.customizer.exceptions import (
    CustomizerDisabledError,
    CustomizerInputMissingError,
    CustomizerRunNotFoundError,
    CustomizerUnavailableError,
)
from app.customizer.models import CustomizerRun, CustomizerRunFile
from app.customizer.runner import Command, RunnerError, get_runner
from app.customizer.schemas import (
    CustomizerOut,
    RunFileOut,
    RunIn,
    RunOut,
)
from app.dependencies import CallerInfo
from app.downloads import signing
from app.downloads.exceptions import DownloadLinkInvalidError
from app.downloads.schemas import DownloadLink
from app.jobs import service as jobs
from app.jobs.models import JobStatus
from app.models import utcnow
from app.permissions import require_member
from app.projects.exceptions import ProjectNotFoundError
from app.projects.models import Project
from app.users.models import User

logger = logging.getLogger("piezario.customizer")

SKIP_DIRS = {"__pycache__", ".pytest_cache"}
HISTORY = 20


def _member_project(db: Session, caller: CallerInfo, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise ProjectNotFoundError
    try:
        require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectNotFoundError from exc
    return project


def _available(project: Project) -> bool:
    return settings.CUSTOMIZER_RUNNER != "off" and project.customize_schema is not None


# --- the form ---------------------------------------------------------------


def get_form(db: Session, caller: CallerInfo, project_id: uuid.UUID) -> CustomizerOut:
    """The form, or why there is none. Member (FR-272)."""
    project = _member_project(db, caller, project_id)
    built = forms.build(db, project) if _available(project) else None
    error = project.customize_error
    if settings.CUSTOMIZER_RUNNER == "off":
        error = "The customizer is switched off on this server."
    elif project.customize and project.customize_schema is None and error is None:
        error = "The form is being read; try again in a minute."
    saved = None
    if built is not None and project.customize_defaults:
        names = {p.name for p in built.params()}
        saved = {k: v for k, v in project.customize_defaults.items() if k in names}
    return CustomizerOut(
        saved=saved or None,
        saved_at=project.customize_defaults_at if saved else None,
        enabled=project.customize_enabled,
        available=built is not None,
        error=error,
        script=introspect.script_of(project),
        runtime=introspect.runtime_of(db, project),
        help=built.help if built else "",
        basic=built.basic if built else [],
        advanced=built.advanced if built else [],
    )


def set_enabled(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, enabled: bool
) -> CustomizerOut:
    """Switch the customizer on or off for a project. Member (FR-280)."""
    project = copies.origin_of(db, _member_project(db, caller, project_id))
    if project.customize_enabled != enabled:
        project.customize_enabled = enabled
        copies.share(db, project)
        audit.record(
            db,
            actor_user_id=caller.user.id,
            channel=caller.channel,
            action="customizer.enabled" if enabled else "customizer.disabled",
            target_type="project",
            target_id=project.id,
            catalog_id=project.catalog_id,
        )
        db.commit()
    return get_form(db, caller, project_id)


def save_defaults(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, body: RunIn | None
) -> CustomizerOut:
    """Save the form's values as where it starts, or clear them. Member.

    The values are checked exactly as a run would check them, and stored
    the way a run stores its params, so a saved form always generates.
    """
    seen = _member_project(db, caller, project_id)
    # Checked by the form looked at; kept with the project, for them all.
    project = copies.origin_of(db, seen)
    if body is None:
        project.customize_defaults = None
        project.customize_defaults_by_user_id = None
        project.customize_defaults_at = None
        action = "customizer.defaults_cleared"
    else:
        argv = _prepare(db, seen, body.params)
        project.customize_defaults = argv.params
        project.customize_defaults_by_user_id = caller.user.id
        project.customize_defaults_at = dt.datetime.now(dt.UTC)
        action = "customizer.defaults_saved"
    copies.share(db, project)
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        action=action,
        target_type="project",
        target_id=project.id,
        catalog_id=project.catalog_id,
    )
    db.commit()
    return get_form(db, caller, project_id)


# --- starting a run ---------------------------------------------------------


def _image(db: Session, project: Project) -> str:
    runtime = introspect.runtime_of(db, project)
    return settings.CUSTOMIZER_RUNTIMES.get(runtime, runtime)


def cache_key(db: Session, project: Project, argv: forms.Argv) -> str:
    """What decides the output, as one hash (FR-276)."""
    data = [
        project.id.hex,
        project.customize_rev,
        _image(db, project),
        sorted((p.rel, p.content_hash) for p in argv.placed),
        argv.argv,
    ]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def _position(db: Session, run: CustomizerRun) -> int | None:
    if run.status != JobStatus.QUEUED:
        return None
    return db.scalar(
        select(func.count())
        .select_from(CustomizerRun)
        .where(
            CustomizerRun.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
            CustomizerRun.created_at < run.created_at,
        )
    )


ACTIVE = (JobStatus.QUEUED, JobStatus.RUNNING)
RECENT = 10


def _expected(db: Session, run: CustomizerRun) -> float | None:
    """The median of the project's recent successful runs, in seconds."""
    spans = db.execute(
        select(CustomizerRun.started_at, CustomizerRun.finished_at)
        .where(
            CustomizerRun.project_id == run.project_id,
            CustomizerRun.status == JobStatus.DONE,
            CustomizerRun.started_at.is_not(None),
            CustomizerRun.finished_at.is_not(None),
        )
        .order_by(CustomizerRun.finished_at.desc())
        .limit(RECENT)
    ).all()
    seconds = sorted(
        (end - start).total_seconds() for start, end in spans if start and end
    )
    return seconds[len(seconds) // 2] if seconds else None


def _slices(db: Session, run: CustomizerRun) -> dict[str, int]:
    """How many slices were made of a run, and how often they were printed."""
    from app.slicing.models import (  # noqa: PLC0415 — slicing imports the runner
        SliceJob,
        SlicePrint,
    )

    made = (
        select(SliceJob.id)
        .join(CustomizerRunFile, CustomizerRunFile.id == SliceJob.run_file_id)
        .where(CustomizerRunFile.run_id == run.id)
    )
    count = select(func.count()).select_from(made.subquery())
    prints = select(func.count(SlicePrint.id)).where(SlicePrint.job_id.in_(made))
    return {"slices": db.scalar(count) or 0, "prints": db.scalar(prints) or 0}


def _out(db: Session, run: CustomizerRun, *, cache_hit: bool = False) -> RunOut:
    files = (
        []
        if run.expired_at is not None
        else db.scalars(
            select(CustomizerRunFile)
            .where(CustomizerRunFile.run_id == run.id)
            .order_by(CustomizerRunFile.rel_path)
        ).all()
    )
    user = db.get(User, run.requested_by_user_id) if run.requested_by_user_id else None
    return RunOut(
        id=run.id,
        name=run.name,
        project_id=run.project_id,
        status=run.status.value,
        cache_hit=cache_hit,
        position=_position(db, run),
        stage=run.stage,
        expected_seconds=_expected(db, run) if run.status in ACTIVE else None,
        params=run.params,
        argv=run.argv,
        runtime=run.runtime,
        channel=run.channel.value,
        requested_by=user.username if user else None,
        error=run.error,
        log_tail=run.log_tail,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        expired=run.expired_at is not None,
        **_slices(db, run),
        files=[
            RunFileOut(id=f.id, rel_path=f.rel_path, size_bytes=f.size_bytes)
            for f in files
        ],
    )


def _prepare(db: Session, project: Project, values: dict[str, object]) -> forms.Argv:
    if not project.customize_enabled or settings.CUSTOMIZER_RUNNER == "off":
        raise CustomizerDisabledError
    built = forms.build(db, project) if _available(project) else None
    if built is None:
        raise CustomizerUnavailableError(project.customize_error)
    _placed, missing = rundir.resolve_inputs(db, project)
    if missing:
        raise CustomizerInputMissingError(missing)
    return forms.to_argv(built, project, dict(values))


def start(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, body: RunIn
) -> tuple[RunOut, bool]:
    """Queue a run, or return the one that already answers it (FR-276).

    The flag says whether a new run was queued.
    """
    project = _member_project(db, caller, project_id)
    argv = _prepare(db, project, body.params)
    key = cache_key(db, project, argv)
    reusable = db.scalars(
        select(CustomizerRun)
        .where(
            CustomizerRun.cache_key == key,
            CustomizerRun.expired_at.is_(None),
            CustomizerRun.status.in_(
                [JobStatus.DONE, JobStatus.QUEUED, JobStatus.RUNNING]
            ),
        )
        .order_by(CustomizerRun.created_at.desc())
    ).first()
    if reusable is not None:
        return _out(db, reusable, cache_hit=reusable.status == JobStatus.DONE), False
    run = CustomizerRun(
        project_id=project.id,
        requested_by_user_id=caller.user.id,
        channel=caller.channel,
        cache_key=key,
        params=argv.params,
        argv=argv.argv,
        runtime=_image(db, project),
        status=JobStatus.QUEUED,
    )
    db.add(run)
    db.flush()
    jobs.enqueue(db, jobs.RUN_CUSTOMIZER, {"run_id": str(run.id)})
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        action="customizer.run",
        target_type="customizer_run",
        target_id=run.id,
        catalog_id=project.catalog_id,
        details={"project_id": str(project.id), "params": argv.params},
    )
    db.commit()
    return _out(db, run), True


def member_run(db: Session, caller: CallerInfo, run_id: uuid.UUID) -> CustomizerRun:
    """The run, for a member of its catalog; not found for anybody else."""
    run = db.get(CustomizerRun, run_id)
    if run is None:
        raise CustomizerRunNotFoundError
    try:
        _member_project(db, caller, run.project_id)
    except ProjectNotFoundError as exc:
        raise CustomizerRunNotFoundError from exc
    return run


def get_run(db: Session, caller: CallerInfo, run_id: uuid.UUID) -> RunOut:
    """Poll one run. Member."""
    return _out(db, member_run(db, caller, run_id))


def name_run(
    db: Session, caller: CallerInfo, run_id: uuid.UUID, name: str | None
) -> RunOut:
    """Give a run a name, or take it away. Member."""
    run = member_run(db, caller, run_id)
    run.name = name or None
    db.commit()
    return _out(db, run)


def list_runs(db: Session, caller: CallerInfo, project_id: uuid.UUID) -> list[RunOut]:
    """The project's recent runs, newest first. Member (FR-280)."""
    project = _member_project(db, caller, project_id)
    runs = db.scalars(
        select(CustomizerRun)
        .where(CustomizerRun.project_id.in_(copies.seen_from(db, project)))
        .order_by(CustomizerRun.created_at.desc())
        .limit(HISTORY)
    ).all()
    return [_out(db, r) for r in runs]


# --- running ----------------------------------------------------------------


def _collect(
    root: Path, workdir: str, before: dict[str, tuple[int, int]]
) -> list[tuple[str, Path]]:
    """Files the run wrote under its project folder.

    New, or touched since assembly: a file rewritten with the same bytes
    as the committed one is still this run's output.
    """
    base = root / workdir
    out: list[tuple[str, Path]] = []
    for path in sorted(base.rglob("*")):
        rel = path.relative_to(base)
        if not path.is_file() or path.is_symlink() or SKIP_DIRS & set(rel.parts):
            continue
        st = path.stat()
        if before.get(f"{workdir}/{rel.as_posix()}") != (st.st_size, st.st_mtime_ns):
            out.append((rel.as_posix(), path))
    return out


def _fail(run: CustomizerRun, error: str, log: str | None = None) -> None:
    run.status = JobStatus.FAILED
    run.stage = None
    run.error = error[:2000]
    run.log_tail = log
    run.finished_at = utcnow()


def _last_line(log: str) -> str:
    lines = [ln.strip() for ln in log.strip().splitlines() if ln.strip()]
    return lines[-1][:500] if lines else "The generator failed without saying why."


def give_up(db: Session, run_id: uuid.UUID, why: str) -> None:
    """Fail a run whose worker never got to say how it went. Commits."""
    run = db.get(CustomizerRun, run_id)
    if run is not None and run.status not in {JobStatus.DONE, JobStatus.FAILED}:
        _fail(run, why)
        db.commit()


def execute(db: Session, run_id: uuid.UUID) -> None:
    """Run one queued generation in the sandbox and store what it wrote."""
    run = db.get(CustomizerRun, run_id)
    if run is None or run.status in {JobStatus.DONE, JobStatus.FAILED}:
        return
    project = db.get(Project, run.project_id)
    run.status = JobStatus.RUNNING
    run.stage = "preparing"
    run.started_at = utcnow()
    db.commit()
    if project is None or not project.active:
        _fail(run, "The project no longer exists.")
        db.commit()
        return
    try:
        argv = _prepare(db, project, run.params)
    except (
        CustomizerDisabledError,
        CustomizerUnavailableError,
        CustomizerInputMissingError,
    ) as exc:
        _fail(run, exc.message)
        db.commit()
        return
    workdir = rundir.workdir(project)
    inputs, _missing = rundir.resolve_inputs(db, project)
    placed = [
        rundir.Placed(f"{workdir}/{f.rel_path}", f.storage_key, f.content_hash)
        for f in rundir.project_files(db, project)
    ]
    placed += inputs + argv.placed
    root = rundir.assemble(run.id, placed)
    before = rundir.stamps(root)

    def progress(stage: str, log: str) -> None:
        # Written as it changes, so a poll sees the script's own output.
        if stage != run.stage or (log and log != run.log_tail):
            run.stage = stage
            run.log_tail = log or run.log_tail
            db.commit()

    try:
        outcome = get_runner().run(
            root,
            Command(
                run_id=str(run.id),
                runtime=introspect.runtime_of(db, project),
                workdir=workdir,
                script=introspect.script_of(project) or "",
                args=run.argv,
            ),
            progress,
        )
        run.stage = "saving"
        db.commit()
        if outcome.timed_out:
            limit = settings.CUSTOMIZER_TIMEOUT_SECONDS
            _fail(run, f"The generator ran longer than {limit} s.", outcome.log)
        elif outcome.exit_code != 0:
            _fail(run, _last_line(outcome.log), outcome.log)
        else:
            _store(
                db,
                project=project,
                run=run,
                root=root,
                workdir=workdir,
                before=before,
                log=outcome.log,
            )
    except RunnerError as exc:
        _fail(run, str(exc))
    finally:
        rundir.remove(run.id)
    db.commit()
    logger.info("run %s %s", run.id, run.status.value)


def _store(  # noqa: PLR0913 — the run's parts
    db: Session,
    *,
    project: Project,
    run: CustomizerRun,
    root: Path,
    workdir: str,
    before: dict[str, tuple[int, int]],
    log: str,
) -> None:
    written = _collect(root, workdir, before)
    total = sum(path.stat().st_size for _rel, path in written)
    if total > settings.CUSTOMIZER_MAX_OUTPUT_BYTES:
        _fail(run, f"The generator wrote {total // 1024**2} MB, over the limit.", log)
        return
    if not written:
        _fail(run, "The generator finished but wrote no files.", log)
        return
    for rel, path in written:
        sha = storage.sha256_file(path)
        key = storage.blob_key(project.catalog_id, sha)
        storage.save_file(path, key)
        db.add(
            CustomizerRunFile(
                run_id=run.id,
                rel_path=rel,
                size_bytes=path.stat().st_size,
                content_hash=sha,
                storage_key=key,
            )
        )
    run.status = JobStatus.DONE
    run.stage = None
    run.log_tail = log
    run.finished_at = utcnow()


# --- downloads and expiry -----------------------------------------------------


def file_link(db: Session, caller: CallerInfo, file_id: uuid.UUID) -> DownloadLink:
    """A signed link to one generated file. Member."""
    f = db.get(CustomizerRunFile, file_id)
    if f is None:
        raise CustomizerRunNotFoundError
    run = member_run(db, caller, f.run_id)
    if run.expired_at is not None:
        raise CustomizerRunNotFoundError
    token, expires = signing.sign("runfile", str(f.id), f.content_hash)
    base = settings.PUBLIC_API_URL.rstrip("/")
    return DownloadLink(
        url=f"{base}/customizer-files/signed/{token}",
        expires_at=dt.datetime.fromtimestamp(expires, tz=dt.UTC),
        filename=f.name,
        size_bytes=f.size_bytes,
    )


def signed_file(db: Session, token: str) -> CustomizerRunFile:
    """The file a link opens; marks the run as downloaded (FR-279)."""
    link = signing.verify(token, "runfile")
    f = db.get(CustomizerRunFile, uuid.UUID(link.id))
    run = db.get(CustomizerRun, f.run_id) if f else None
    if f is None or run is None or run.expired_at is not None:
        raise DownloadLinkInvalidError
    if f.content_hash != link.version:
        raise DownloadLinkInvalidError
    run.last_downloaded_at = utcnow()
    db.commit()
    return f


def _referenced(db: Session, key: str) -> bool:
    # Slices share the store; one check covers every table.
    from app.slicing.service import referenced  # noqa: PLC0415 — slicing imports the runner

    return referenced(db, key)


def expire(db: Session, now: dt.datetime | None = None) -> int:
    """Drop the files of runs untouched for the expiry period (FR-279).

    The run row stays: its params are what regenerates it.
    """
    from app.slicing import feedback  # noqa: PLC0415 — slicing imports the runner

    now = now or utcnow()
    cutoff = now - dt.timedelta(days=settings.CUSTOMIZER_EXPIRE_DAYS)
    # One with a name was meant to be found again, and a part whose slice
    # was named, printed or commented on stays openable.
    wanted = select(CustomizerRunFile.run_id).where(
        CustomizerRunFile.id.in_(feedback.runs_kept())
    )
    stale = db.scalars(
        select(CustomizerRun).where(
            CustomizerRun.status == JobStatus.DONE,
            CustomizerRun.expired_at.is_(None),
            func.coalesce(CustomizerRun.last_downloaded_at, CustomizerRun.finished_at)
            < cutoff,
            CustomizerRun.name.is_(None),
            CustomizerRun.id.not_in(wanted),
        )
    ).all()
    for run in stale:
        run.expired_at = now
    db.flush()
    for run in stale:
        keys = db.scalars(
            select(CustomizerRunFile.storage_key).where(
                CustomizerRunFile.run_id == run.id
            )
        ).all()
        for key in set(keys):
            if not _referenced(db, key):
                storage.delete(key)
    db.commit()
    return len(stale)
