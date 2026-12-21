"""The worker: ``python -m app.jobs.worker``.

Drains the job queue, and once a minute enqueues the scheduled syncs
that are due (FR-042). Safe to run more than one replica.
"""

import datetime as dt
import logging
import signal
import time
import uuid
from collections.abc import Callable
from types import FrameType

from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.jobs import service as jobs
from app.jobs.models import Job
from app.sources import scheduler
from app.sources.sync import run_sync

logger = logging.getLogger("piezario.worker")

Handler = Callable[[Session, Job], None]


def _sync(db: Session, job: Job) -> None:
    run_sync(db, uuid.UUID(str(job.payload["sync_run_id"])))


HANDLERS: dict[str, Handler] = {jobs.SYNC_CATALOG_SOURCE: _sync}


def run_one(db: Session) -> bool:
    """Claim and run one job. False when the queue was empty."""
    job = jobs.claim(db)
    if job is None:
        return False
    handler = HANDLERS.get(job.kind)
    if handler is None:
        jobs.finish(db, job, f"Unknown job kind {job.kind!r}.")
        return True
    logger.info("job %s %s started", job.kind, job.id)
    try:
        handler(db, job)
    except Exception as exc:
        logger.exception("job %s %s failed", job.kind, job.id)
        db.rollback()
        jobs.finish(db, job, str(exc)[:2000])
    else:
        jobs.finish(db, job)
        logger.info("job %s %s done", job.kind, job.id)
    return True


def main() -> None:
    """Loop until SIGTERM."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    stopping = False

    def stop(_sig: int, _frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    stale = dt.timedelta(seconds=settings.SYNC_STALE_AFTER_SECONDS)
    with SessionLocal() as db:
        jobs.requeue_stale(db, stale)
        scheduler.fail_stale_runs(db, stale)
    logger.info("worker started")
    next_tick = 0.0
    while not stopping:
        with SessionLocal() as db:
            if time.monotonic() >= next_tick:
                scheduler.enqueue_due(db)
                next_tick = time.monotonic() + settings.SCHEDULER_TICK_SECONDS
            worked = run_one(db)
        if not worked:
            time.sleep(settings.WORKER_POLL_SECONDS)
    logger.info("worker stopped")


if __name__ == "__main__":
    main()
