"""Scheduled syncs (FR-042) and recovery from a worker that died."""

import datetime as dt
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalogs.models import Catalog
from app.models import utcnow
from app.sources.exceptions import SyncAlreadyRunningError
from app.sources.models import CatalogSource, SyncRun, SyncStatus

logger = logging.getLogger(__name__)


def enqueue_due(db: Session) -> int:
    """Start a sync for every source whose interval has elapsed."""
    from app.sources.service import start_sync  # noqa: PLC0415 — avoids a cycle

    now = utcnow()
    sources = db.scalars(
        select(CatalogSource)
        .join(Catalog, Catalog.id == CatalogSource.catalog_id)
        .where(
            CatalogSource.active,
            Catalog.active,
            CatalogSource.sync_interval_minutes.is_not(None),
            CatalogSource.last_status != SyncStatus.RUNNING,
        )
    ).all()
    started = 0
    for source in sources:
        interval = dt.timedelta(minutes=source.sync_interval_minutes or 0)
        if source.last_synced_at and now - source.last_synced_at < interval:
            continue
        try:
            start_sync(db, source.catalog_id, trigger="schedule", requested_by=None)
            db.commit()
            started += 1
        except SyncAlreadyRunningError:
            db.rollback()
    if started:
        logger.info("scheduled %d syncs", started)
    return started


def fail_stale_runs(db: Session, older_than: dt.timedelta) -> int:
    """Close runs left "running" by a worker that died. Commits."""
    cutoff = utcnow() - older_than
    runs = db.scalars(
        select(SyncRun).where(
            SyncRun.status == SyncStatus.RUNNING, SyncRun.started_at < cutoff
        )
    ).all()
    for run in runs:
        run.status = SyncStatus.FAILED
        run.error = "The sync was interrupted. Start it again."
        run.error_code = "SYNC_INTERRUPTED"
        run.finished_at = utcnow()
        source = db.scalar(
            select(CatalogSource).where(
                CatalogSource.catalog_id == run.catalog_id, CatalogSource.active
            )
        )
        if source is not None and source.last_status is SyncStatus.RUNNING:
            source.last_status = SyncStatus.FAILED
            source.last_error = run.error
    db.commit()
    return len(runs)
