"""Catalogs and members. Every route goes through the membership gate."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.catalogs import service
from app.catalogs.schemas import (
    AuditEntryOut,
    CatalogCreate,
    CatalogOut,
    CatalogUpdate,
    MemberAdd,
    MemberCandidate,
    MemberOut,
    MemberRoleChange,
)
from app.dependencies import Caller, DbSession, SessionCaller

router = APIRouter(prefix="/catalogs", tags=["catalogs"])


@router.get("", response_model=list[CatalogOut])
def list_catalogs(db: DbSession, caller: Caller) -> list[CatalogOut]:
    """The caller's catalogs."""
    return service.list_catalogs(db, caller)


@router.post("", response_model=CatalogOut, status_code=status.HTTP_201_CREATED)
def create_catalog(db: DbSession, caller: Caller, body: CatalogCreate) -> CatalogOut:
    """Create a catalog; the caller becomes its owner (FR-021)."""
    return service.create_catalog(db, caller, body)


@router.get("/by-slug/{slug}", response_model=CatalogOut)
def get_by_slug(db: DbSession, caller: Caller, slug: str) -> CatalogOut:
    """One catalog by its address. Member."""
    return service.get_catalog_by_slug(db, caller, slug)


@router.get("/{catalog_id}", response_model=CatalogOut)
def get_catalog(db: DbSession, caller: Caller, catalog_id: uuid.UUID) -> CatalogOut:
    """One catalog. Member."""
    return service.get_catalog(db, caller, catalog_id)


@router.patch("/{catalog_id}", response_model=CatalogOut)
def update_catalog(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: CatalogUpdate
) -> CatalogOut:
    """Name, description, import folders. Member."""
    return service.update_catalog(db, caller, catalog_id, body)


@router.delete("/{catalog_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_catalog(db: DbSession, caller: SessionCaller, catalog_id: uuid.UUID) -> None:
    """Soft delete (FR-033). Owner."""
    service.delete_catalog(db, caller, catalog_id)


@router.get("/{catalog_id}/members", response_model=list[MemberOut])
def list_members(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> list[MemberOut]:
    """Member."""
    return service.list_members(db, caller, catalog_id)


@router.get("/{catalog_id}/member-candidates", response_model=list[MemberCandidate])
def member_candidates(
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    q: Annotated[str, Query(max_length=64)] = "",
) -> list[MemberCandidate]:
    """Users an owner could add, for the add-member field. Owner."""
    return service.member_candidates(db, caller, catalog_id, q)


@router.post(
    "/{catalog_id}/members",
    response_model=MemberOut,
    status_code=status.HTTP_201_CREATED,
)
def add_member(
    db: DbSession, caller: SessionCaller, catalog_id: uuid.UUID, body: MemberAdd
) -> MemberOut:
    """Add an existing user (FR-027). Owner."""
    return service.add_member(db, caller, catalog_id, body.username, body.role)


@router.patch("/{catalog_id}/members/{user_id}", response_model=MemberOut)
def change_member_role(
    db: DbSession,
    caller: SessionCaller,
    catalog_id: uuid.UUID,
    user_id: uuid.UUID,
    body: MemberRoleChange,
) -> MemberOut:
    """Owner."""
    return service.change_member_role(db, caller, catalog_id, user_id, body.role)


@router.delete(
    "/{catalog_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_member(
    db: DbSession, caller: SessionCaller, catalog_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """Owner. Refused for the last owner (FR-028)."""
    service.remove_member(db, caller, catalog_id, user_id)


@router.get("/{catalog_id}/audit", response_model=list[AuditEntryOut])
def recent_activity(
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AuditEntryOut]:
    """The catalog's recent history. Member."""
    return service.recent_activity(db, caller, catalog_id, limit)
