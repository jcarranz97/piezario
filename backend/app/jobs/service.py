"""Enqueueing and claiming jobs.

``claim`` uses ``FOR UPDATE SKIP LOCKED``, so two workers never take the
same job and no broker is needed.
"""

import datetime as dt
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import func, select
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


# Jobs that may simply be run again from the start.
AGAIN = {RUN_SLICE, RUN_CUSTOMIZER}
TRIES = 2
# Between a job being marked running and its worker holding it.
SETTLE = dt.timedelta(seconds=30)
CUT_SHORT = "It was cut short more than once: the worker stopped while running it."


def _lock(job_id: uuid.UUID) -> int:
    return int.from_bytes(job_id.bytes[:8], "big", signed=True)


@contextmanager
def holding(db: Session, job_id: uuid.UUID) -> Iterator[None]:
    """Hold a job while it runs, on a connection of its own.

    However the worker dies, the database lets go of it then, which is how
    ``recover`` knows.
    """
    engine = db.get_bind().engine
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(select(func.pg_advisory_lock(_lock(job_id))))
        try:
            yield
        finally:
            conn.execute(select(func.pg_advisory_unlock(_lock(job_id))))


def recover(db: Session) -> list[Job]:
    """Put back the jobs of workers that died; those given up on. Commits.

    One that is cut short every time is most likely what kills them.
    """
    given_up: list[Job] = []
    rows = db.scalars(
        select(Job).where(
            Job.status == JobStatus.RUNNING, Job.started_at < utcnow() - SETTLE
        )
    ).all()
    for job in rows:
        if not db.scalar(select(func.pg_try_advisory_xact_lock(_lock(job.id)))):
            continue  # somebody is at it
        if job.kind in AGAIN and job.attempts < TRIES:
            job.status = JobStatus.QUEUED
            job.run_after = utcnow()
            continue
        job.status = JobStatus.FAILED
        job.error = "The worker stopped while running this job."
        job.finished_at = utcnow()
        given_up.append(job)
    db.commit()
    return given_up
