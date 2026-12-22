"""Catalogs and their members (FR-021 to FR-028, FR-033)."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit_log import service as audit_log
from app.audit_log.models import AuditLog
from app.catalogs.exceptions import (
    AlreadyMemberError,
    CatalogNotFoundError,
    CatalogSlugTakenError,
    LastOwnerError,
    MemberNotFoundError,
)
from app.catalogs.models import Catalog, CatalogMember, MemberRole
from app.catalogs.schemas import (
    AuditEntryOut,
    CatalogCreate,
    CatalogOut,
    CatalogUpdate,
    MemberCandidate,
    MemberOut,
)
from app.dependencies import CallerInfo
from app.handles import check_not_reserved, handle_owner
from app.permissions import require_member, require_owner
from app.sources import service as sources
from app.users.exceptions import UserNotFoundError
from app.users.models import User


def _member_counts(db: Session, catalog_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(CatalogMember.catalog_id, func.count())
        .join(User, User.id == CatalogMember.user_id)
        .where(
            CatalogMember.catalog_id.in_(catalog_ids),
            CatalogMember.active,
            User.active,
        )
        .group_by(CatalogMember.catalog_id)
    ).all()
    return {r[0]: r[1] for r in rows}


def _out(catalog: Catalog, role: MemberRole, member_count: int) -> CatalogOut:
    fields = {
        name: getattr(catalog, name)
        for name in CatalogOut.model_fields
        if name not in {"my_role", "member_count"}
    }
    return CatalogOut(**fields, my_role=role, member_count=member_count)


def _audit(  # noqa: PLR0913
    db: Session,
    caller: CallerInfo,
    *,
    catalog_id: uuid.UUID,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    details: dict[str, object] | None = None,
) -> None:
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details,
    )


def create_catalog(db: Session, caller: CallerInfo, data: CatalogCreate) -> CatalogOut:
    """FR-021. The creator becomes its first owner."""
    check_not_reserved(data.slug)
    if handle_owner(db, data.slug) is not None:
        raise CatalogSlugTakenError(data.slug)
    # Before anything is saved: a wrong address leaves no catalog behind.
    repo = sources.check_repo(data.import_from) if data.import_from else None

    catalog = Catalog(
        slug=data.slug,
        name=data.name.strip(),
        description=(data.description or "").strip() or None,
        source_type=data.source_type,
    )
    db.add(catalog)
    db.flush()
    db.add(
        CatalogMember(
            catalog_id=catalog.id,
            user_id=caller.user.id,
            role=MemberRole.OWNER,
            added_by_user_id=caller.user.id,
        )
    )
    _audit(
        db,
        caller,
        catalog_id=catalog.id,
        action="CATALOG_CREATED",
        target_type="catalog",
        target_id=catalog.id,
        details={"slug": catalog.slug, "source_type": catalog.source_type.value},
    )
    if repo is not None:
        sources.begin_import(db, caller, catalog.id, repo)
    db.commit()
    return _out(catalog, MemberRole.OWNER, 1)


def list_catalogs(db: Session, caller: CallerInfo) -> list[CatalogOut]:
    """The caller's catalogs, by name."""
    rows = db.execute(
        select(Catalog, CatalogMember.role)
        .join(CatalogMember, CatalogMember.catalog_id == Catalog.id)
        .where(
            CatalogMember.user_id == caller.user.id,
            CatalogMember.active,
            Catalog.active,
        )
        .order_by(func.lower(Catalog.name))
    ).all()
    counts = _member_counts(db, [r[0].id for r in rows])
    return [_out(c, role, counts.get(c.id, 0)) for c, role in rows]


def get_catalog(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> CatalogOut:
    """One catalog, for a member."""
    catalog, role = require_member(db, catalog_id, caller.user)
    return _out(catalog, role, _member_counts(db, [catalog.id]).get(catalog.id, 0))


def get_catalog_by_slug(db: Session, caller: CallerInfo, slug: str) -> CatalogOut:
    """Resolve ``/{slug}``. A non-member gets the same 404 as a missing slug."""
    catalog_id = db.scalar(
        select(Catalog.id).where(Catalog.slug == slug.lower(), Catalog.active)
    )
    if catalog_id is None:
        raise CatalogNotFoundError(slug)
    return get_catalog(db, caller, catalog_id)


def update_catalog(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, data: CatalogUpdate
) -> CatalogOut:
    """Any member may rename, describe, or change the import folders."""
    catalog, _role = require_member(db, catalog_id, caller.user)
    changes: dict[str, object] = {}
    for field, value in data.model_dump(exclude_unset=True).items():
        if field == "name":
            if value is None:
                continue
            value = value.strip()  # noqa: PLW2901
        if field == "description":
            value = (value or "").strip() or None  # noqa: PLW2901
        if field in {"exclude", "output_dirs"} and value is None:
            continue
        if getattr(catalog, field) != value:
            changes[field] = value
            setattr(catalog, field, value)
    if changes:
        _audit(
            db,
            caller,
            catalog_id=catalog.id,
            action="CATALOG_EDITED",
            target_type="catalog",
            target_id=catalog.id,
            details=changes,
        )
        db.commit()
    return get_catalog(db, caller, catalog.id)


def delete_catalog(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> None:
    """FR-033: a soft delete. Owners only. Frees the slug."""
    catalog = require_owner(db, catalog_id, caller.user)
    catalog.active = False
    _audit(
        db,
        caller,
        catalog_id=catalog.id,
        action="CATALOG_DELETED",
        target_type="catalog",
        target_id=catalog.id,
        details={"slug": catalog.slug},
    )
    db.commit()


def list_members(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> list[MemberOut]:
    """Owners first, then editors, by username."""
    require_member(db, catalog_id, caller.user)
    rows = db.execute(
        select(User, CatalogMember)
        .join(CatalogMember, CatalogMember.user_id == User.id)
        .where(CatalogMember.catalog_id == catalog_id, CatalogMember.active)
        .order_by(CatalogMember.role, func.lower(User.username))
    ).all()
    return [
        MemberOut(
            user_id=u.id,
            username=u.username,
            display_name=u.display_name,
            role=m.role,
            since=m.created_at,
        )
        for u, m in rows
        if u.active
    ]


CANDIDATE_LIMIT = 8


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def member_candidates(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, query: str
) -> list[MemberCandidate]:
    """Active users who are not members yet, matching ``query``.

    Owners only, since only they can add. Usernames match by prefix,
    display names anywhere, both case-insensitively; prefix matches first.
    """
    require_owner(db, catalog_id, caller.user)
    q = _like_escape(query.strip().lower())
    if not q:
        return []
    members = select(CatalogMember.user_id).where(
        CatalogMember.catalog_id == catalog_id, CatalogMember.active
    )
    by_username = func.lower(User.username).like(f"{q}%", escape="\\")
    users = db.scalars(
        select(User)
        .where(
            User.active,
            User.id.not_in(members),
            by_username | func.lower(User.display_name).like(f"%{q}%", escape="\\"),
        )
        .order_by(by_username.desc(), User.username)
        .limit(CANDIDATE_LIMIT)
    ).all()
    return [
        MemberCandidate(user_id=u.id, username=u.username, display_name=u.display_name)
        for u in users
    ]


def _active_membership(
    db: Session, catalog_id: uuid.UUID, user_id: uuid.UUID
) -> CatalogMember:
    member = db.scalar(
        select(CatalogMember).where(
            CatalogMember.catalog_id == catalog_id,
            CatalogMember.user_id == user_id,
            CatalogMember.active,
        )
    )
    if member is None:
        raise MemberNotFoundError(user_id)
    return member


def _other_owners(db: Session, catalog_id: uuid.UUID, user_id: uuid.UUID) -> int:
    """Active owners other than ``user_id``, rows locked (FR-028)."""
    return len(
        db.scalars(
            select(CatalogMember.id)
            .join(User, User.id == CatalogMember.user_id)
            .where(
                CatalogMember.catalog_id == catalog_id,
                CatalogMember.role == MemberRole.OWNER,
                CatalogMember.active,
                CatalogMember.user_id != user_id,
                User.active,
            )
            .with_for_update(of=CatalogMember)
        ).all()
    )


def add_member(
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    username: str,
    role: MemberRole,
) -> MemberOut:
    """FR-027: owners add existing, active users."""
    require_owner(db, catalog_id, caller.user)
    user = db.scalar(
        select(User).where(
            func.lower(User.username) == username.strip().lower(), User.active
        )
    )
    if user is None:
        raise UserNotFoundError(username)
    exists = db.scalar(
        select(CatalogMember.id).where(
            CatalogMember.catalog_id == catalog_id,
            CatalogMember.user_id == user.id,
            CatalogMember.active,
        )
    )
    if exists is not None:
        raise AlreadyMemberError(user.username)

    member = CatalogMember(
        catalog_id=catalog_id,
        user_id=user.id,
        role=role,
        added_by_user_id=caller.user.id,
    )
    db.add(member)
    db.flush()
    _audit(
        db,
        caller,
        catalog_id=catalog_id,
        action="MEMBER_ADDED",
        target_type="user",
        target_id=user.id,
        details={"username": user.username, "role": role.value},
    )
    db.commit()
    return MemberOut(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=role,
        since=member.created_at,
    )


def change_member_role(
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    user_id: uuid.UUID,
    role: MemberRole,
) -> MemberOut:
    """Promote to owner or demote to editor; the last owner stays (FR-028)."""
    require_owner(db, catalog_id, caller.user)
    member = _active_membership(db, catalog_id, user_id)
    user = db.get(User, user_id)
    assert user is not None  # noqa: S101 — the FK guarantees it
    if member.role != role:
        if (
            member.role is MemberRole.OWNER
            and _other_owners(db, catalog_id, user_id) == 0
        ):
            raise LastOwnerError
        previous = member.role
        member.role = role
        _audit(
            db,
            caller,
            catalog_id=catalog_id,
            action="MEMBER_ROLE_CHANGED",
            target_type="user",
            target_id=user_id,
            details={
                "username": user.username,
                "from": previous.value,
                "to": role.value,
            },
        )
        db.commit()
    return MemberOut(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=member.role,
        since=member.created_at,
    )


def remove_member(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """FR-027. An owner may remove themselves if another owner remains."""
    require_owner(db, catalog_id, caller.user)
    member = _active_membership(db, catalog_id, user_id)
    if member.role is MemberRole.OWNER and _other_owners(db, catalog_id, user_id) == 0:
        raise LastOwnerError
    member.active = False
    user = db.get(User, user_id)
    _audit(
        db,
        caller,
        catalog_id=catalog_id,
        action="MEMBER_REMOVED",
        target_type="user",
        target_id=user_id,
        details={"username": user.username if user else None},
    )
    db.commit()


def recent_activity(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, limit: int
) -> list[AuditEntryOut]:
    """The catalog's audit log, newest first."""
    require_member(db, catalog_id, caller.user)
    rows = db.execute(
        select(AuditLog, User.username)
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .where(AuditLog.catalog_id == catalog_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    ).all()
    return [
        AuditEntryOut(
            id=a.id,
            actor=username,
            channel=a.channel,
            action=a.action,
            target_type=a.target_type,
            details=a.details,
            created_at=a.created_at,
        )
        for a, username in rows
    ]
