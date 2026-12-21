"""Summarising ``.3mf`` files in the background (FR-087, NFR-003).

Any ``.3mf`` without a summary row is pending, whatever brought it in —
a sync, an upload, a file that predates this code. The worker's tick
queues one job while anything is pending; each job does a batch and
queues the next. Identical bytes are read once: a file whose content
hash already has a summary copies it.
"""

import logging

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from app import storage
from app.jobs import service as jobs
from app.jobs.models import Job, JobStatus
from app.projects.models import ProjectFile
from app.slices.extract import Summary, UnreadableError, read
from app.slices.models import SliceSummary

logger = logging.getLogger(__name__)

BATCH = 25


def _pending() -> Select[ProjectFile]:
    return select(ProjectFile).where(
        ProjectFile.active,
        func.lower(ProjectFile.rel_path).like("%.3mf"),
        ~exists().where(SliceSummary.project_file_id == ProjectFile.id),
    )


def queue_if_pending(db: Session) -> bool:
    """Queue a summary job if files wait and none is queued. Commits."""
    waiting = db.scalar(select(exists(_pending())))
    queued = db.scalar(
        select(
            exists().where(
                Job.kind == jobs.SUMMARIZE_SLICES,
                Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
            )
        )
    )
    if waiting and not queued:
        jobs.enqueue(db, jobs.SUMMARIZE_SLICES, {})
    db.commit()
    return bool(waiting and not queued)


def _row(f: ProjectFile, s: Summary, error: str | None = None) -> SliceSummary:
    return SliceSummary(
        project_file_id=f.id,
        content_hash=f.content_hash,
        sliced=s.sliced,
        plates=s.plates,
        grams=s.grams,
        seconds=s.seconds,
        printer=s.printer,
        nozzle=s.nozzle,
        supports=s.supports,
        filaments=s.filaments,
        error=error,
    )


def summarize(db: Session, f: ProjectFile) -> SliceSummary:
    """Read one file, or copy what its identical twin already says."""
    twin = db.scalar(
        select(SliceSummary).where(SliceSummary.content_hash == f.content_hash).limit(1)
    )
    if twin is not None:
        copy = SliceSummary(
            project_file_id=f.id,
            content_hash=f.content_hash,
            sliced=twin.sliced,
            plates=twin.plates,
            grams=twin.grams,
            seconds=twin.seconds,
            printer=twin.printer,
            nozzle=twin.nozzle,
            supports=twin.supports,
            filaments=twin.filaments,
            error=twin.error,
        )
        db.add(copy)
        return copy
    try:
        with storage.open_blob(f.storage_key) as handle:
            row = _row(f, read(handle))
    except (UnreadableError, OSError) as exc:
        row = _row(f, Summary(), str(exc)[:500])
    db.add(row)
    return row


def run_batch(db: Session) -> int:
    """Summarise up to a batch of pending files; queue more if any remain."""
    files = db.scalars(_pending().order_by(ProjectFile.created_at).limit(BATCH)).all()
    for f in files:
        summarize(db, f)
        db.flush()
    db.commit()
    if len(files) == BATCH:
        queue_if_pending(db)
    return len(files)
