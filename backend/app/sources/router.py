"""The linked repository, syncs and the sync review."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.dependencies import Caller, DbSession, SessionCaller
from app.sources import service
from app.sources.schemas import (
    ImportFrom,
    ImportOut,
    SourceOut,
    SourceSave,
    SyncChangeOut,
    SyncOut,
    SyncReviewOut,
    SyncStarted,
)

router = APIRouter(tags=["sources"])


@router.get("/catalogs/{catalog_id}/source", response_model=SourceOut | None)
def get_source(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> SourceOut | None:
    """The linked repository, or null. Member."""
    return service.get_source(db, caller, catalog_id)


@router.put("/catalogs/{catalog_id}/source", response_model=SourceOut)
def save_source(
    db: DbSession, caller: SessionCaller, catalog_id: uuid.UUID, body: SourceSave
) -> SourceOut:
    """Link or update the repository and its token. Owner."""
    return service.save_source(db, caller, catalog_id, body)


@router.post(
    "/catalogs/{catalog_id}/sync",
    response_model=SyncStarted,
    status_code=status.HTTP_202_ACCEPTED,
)
def sync(db: DbSession, caller: Caller, catalog_id: uuid.UUID) -> SyncStarted:
    """Queue a sync. Member."""
    return service.request_sync(db, caller, catalog_id)


@router.get("/catalogs/{catalog_id}/import", response_model=ImportOut | None)
def get_import(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> ImportOut | None:
    """The copy a hosted catalog was filled with, or null. Member."""
    return service.get_import(db, caller, catalog_id)


@router.post(
    "/catalogs/{catalog_id}/import",
    response_model=SyncStarted,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_import(
    db: DbSession, caller: SessionCaller, catalog_id: uuid.UUID, body: ImportFrom
) -> SyncStarted:
    """Copy a repository into an empty hosted catalog, once. Owner (FR-324)."""
    return service.request_import(db, caller, catalog_id, body)


@router.get("/catalogs/{catalog_id}/syncs", response_model=list[SyncOut])
def list_syncs(
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[SyncOut]:
    """Recent syncs, newest first. Member."""
    return service.list_syncs(db, caller, catalog_id, limit)


@router.get("/catalogs/{catalog_id}/syncs/{sync_id}", response_model=SyncOut)
def get_sync(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, sync_id: uuid.UUID
) -> SyncOut:
    """Poll one sync. Member."""
    return service.get_sync(db, caller, catalog_id, sync_id)


@router.get("/catalogs/{catalog_id}/sync-review", response_model=SyncReviewOut)
def sync_review(db: DbSession, caller: Caller, catalog_id: uuid.UUID) -> SyncReviewOut:
    """What the last sync changed; suspected moves awaiting a decision. Member."""
    return service.sync_review(db, caller, catalog_id)


@router.post("/sync-changes/{change_id}/confirm-move", response_model=SyncChangeOut)
def confirm_move(db: DbSession, caller: Caller, change_id: uuid.UUID) -> SyncChangeOut:
    """It was a rename: carry the uploads over. Member (FR-220)."""
    return service.confirm_move(db, caller, change_id)


@router.post("/sync-changes/{change_id}/reject-move", response_model=SyncChangeOut)
def reject_move(db: DbSession, caller: Caller, change_id: uuid.UUID) -> SyncChangeOut:
    """Not a rename: remove the old project. Member (FR-221)."""
    return service.reject_move(db, caller, change_id)
