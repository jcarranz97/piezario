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
from pathlib import Path
from types import FrameType

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection
from sqlalchemy.orm import Session

from app.changes import copies, push
from app.config import settings
from app.customizer import introspect, runs as customizer_runs
from app.database import SessionLocal, engine
from app.jobs import service as jobs
from app.jobs.models import Job
from app.slices import service as slices
from app.slicing import service as slicing
from app.sources import scheduler
from app.sources.sync import run_sync
from app.uploads import service as uploads

logger = logging.getLogger("piezario.worker")

Handler = Callable[[Session, Job], None]


def _sync(db: Session, job: Job) -> None:
    run_sync(db, uuid.UUID(str(job.payload["sync_run_id"])))


def _ingest(db: Session, job: Job) -> None:
    uploads.ingest(db, uuid.UUID(str(job.payload["upload_id"])))


def _slices(db: Session, _job: Job) -> None:
    slices.run_batch(db)


def _introspect(db: Session, _job: Job) -> None:
    introspect.run_batch(db)


def _generate(db: Session, job: Job) -> None:
    customizer_runs.execute(db, uuid.UUID(str(job.payload["run_id"])))


def _install_slicer(db: Session, job: Job) -> None:
    slicing.install(db, uuid.UUID(str(job.payload["version_id"])))


def _slice(db: Session, job: Job) -> None:
    slicing.execute(db, uuid.UUID(str(job.payload["slice_id"])))


HANDLERS: dict[str, Handler] = {
    jobs.SYNC_CATALOG_SOURCE: _sync,
    jobs.INGEST_UPLOAD: _ingest,
    jobs.SUMMARIZE_SLICES: _slices,
    jobs.INTROSPECT_CUSTOMIZERS: _introspect,
    jobs.RUN_CUSTOMIZER: _generate,
    jobs.INSTALL_SLICER: _install_slicer,
    jobs.RUN_SLICE: _slice,
}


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
        with jobs.holding(db, job.id):
            handler(db, job)
    except Exception as exc:
        logger.exception("job %s %s failed", job.kind, job.id)
        db.rollback()
        jobs.finish(db, job, str(exc)[:2000])
    else:
        jobs.finish(db, job)
        logger.info("job %s %s done", job.kind, job.id)
    return True


# Those whose own row says how they go; the others are followed elsewhere.
GIVE_UP: dict[str, tuple[Callable[[Session, uuid.UUID, str], None], str]] = {
    jobs.RUN_SLICE: (slicing.give_up, "slice_id"),
    jobs.RUN_CUSTOMIZER: (customizer_runs.give_up, "run_id"),
}


def recover(db: Session) -> None:
    """Run again what a worker that died left, or say that it failed."""
    for job in jobs.recover(db):
        logger.warning("job %s %s given up", job.kind, job.id)
        if job.kind in GIVE_UP:
            fail, key = GIVE_UP[job.kind]
            fail(db, uuid.UUID(str(job.payload[key])), jobs.CUT_SHORT)


BACKEND_DIR = Path(__file__).resolve().parents[2]


def schema_is_current(conn: Connection) -> bool:
    """Whether the database is at the migration head this code expects."""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    heads = set(ScriptDirectory.from_config(cfg).get_heads())
    return set(MigrationContext.configure(conn).get_current_heads()) == heads


def wait_for_schema(stopping: Callable[[], bool]) -> None:
    """Block until the backend pod's migration has run.

    The worker and the backend roll out together, and only the backend
    migrates; without this the worker queries tables that do not exist
    yet and crash-loops through every release that adds one.
    """
    while not stopping():
        try:
            with engine.connect() as conn:
                if schema_is_current(conn):
                    return
        except Exception:
            logger.info("database not reachable yet")
        else:
            logger.info("waiting for migrations")
        time.sleep(settings.WORKER_POLL_SECONDS)


def main() -> None:
    """Loop until SIGTERM."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    # One line per poll of a sandbox Job is noise; failures still show.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stopping = False

    def stop(_sig: int, _frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    wait_for_schema(lambda: stopping)
    if stopping:
        return
    stale = dt.timedelta(seconds=settings.SYNC_STALE_AFTER_SECONDS)
    with SessionLocal() as db:
        scheduler.fail_stale_runs(db, stale)
    logger.info("worker started")
    next_tick = 0.0
    while not stopping:
        with SessionLocal() as db:
            if time.monotonic() >= next_tick:
                recover(db)
                scheduler.enqueue_due(db)
                uploads.expire_abandoned(db)
                slices.queue_if_pending(db)
                introspect.queue_if_pending(db)
                customizer_runs.expire(db)
                slicing.expire(db)
                push.drop_unclaimed(db)
                copies.drop_unused(db)
                next_tick = time.monotonic() + settings.SCHEDULER_TICK_SECONDS
            worked = run_one(db)
        if not worked:
            time.sleep(settings.WORKER_POLL_SECONDS)
    logger.info("worker stopped")


if __name__ == "__main__":
    main()
