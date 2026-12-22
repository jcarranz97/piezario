"""Enqueueing and claiming jobs.

``claim`` uses ``FOR UPDATE SKIP LOCKED``, so two workers never take the
same job and no broker is needed.
"""

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.jobs.models import Job, JobStatus
from app.models import utcnow

SYNC_CATALOG_SOURCE = "sync_catalog_source"
INGEST_UPLOAD = "ingest_upload"
SUMMARIZE_SLICES = "summarize_slices"
INTROSPECT_CUSTOMIZERS = "introspect_customizers"
RUN_CUSTOMIZER = "run_customizer"
INSTALL_SLICER = "install_slicer"
RUN_SLICE = "run_slice"


def enqueue(db: Session, kind: str, payload: dict[str, Any]) -> Job:
    """Add a job; it runs once the caller's transaction commits."""
    job = Job(kind=kind, payload=payload)
    db.add(job)
    db.flush()
    return job


def claim(db: Session) -> Job | None:
    """Take the oldest due job, marking it running. Commits."""
    job = db.scalar(
        select(Job)
        .where(Job.status == JobStatus.QUEUED, Job.run_after <= utcnow())
        .order_by(Job.run_after)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        db.rollback()
        return None
    job.status = JobStatus.RUNNING
    job.attempts += 1
    job.started_at = utcnow()
    db.commit()
    return job


def finish(db: Session, job: Job, error: str | None = None) -> None:
    """Record a job's outcome. Commits."""
    job.status = JobStatus.FAILED if error else JobStatus.DONE
    job.error = error
    job.finished_at = utcnow()
    db.commit()


def requeue_stale(db: Session, older_than: dt.timedelta) -> int:
    """Put back jobs left running by a worker that died. Commits."""
    cutoff = utcnow() - older_than
    jobs = db.scalars(
        select(Job).where(Job.status == JobStatus.RUNNING, Job.started_at < cutoff)
    ).all()
    for job in jobs:
        job.status = JobStatus.FAILED
        job.error = "The worker stopped while running this job."
        job.finished_at = utcnow()
    db.commit()
    return len(jobs)
