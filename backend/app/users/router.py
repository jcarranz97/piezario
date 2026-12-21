"""Account administration. Admin only, session only."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.audit_log.models import ActionChannel
from app.dependencies import AdminUser, CallerInfo, DbSession
from app.users import service
from app.users.schemas import (
    PasswordReset,
    RoleChange,
    UserCreate,
    UserList,
    UserOut,
)

router = APIRouter(prefix="/users", tags=["users"])


def _as_caller(admin: AdminUser) -> CallerInfo:
    return CallerInfo(user=admin, channel=ActionChannel.WEB)


@router.get("", response_model=UserList)
def list_users(
    db: DbSession,
    _admin: AdminUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> UserList:
    """Every account."""
    users, total = service.list_users(db, limit, offset)
    return UserList(
        items=[UserOut.model_validate(u) for u in users],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(db: DbSession, admin: AdminUser, body: UserCreate) -> UserOut:
    """Create an account (FR-282)."""
    return UserOut.model_validate(service.create_user(db, _as_caller(admin), body))


@router.post("/{user_id}/password", response_model=UserOut)
def reset_password(
    db: DbSession, admin: AdminUser, user_id: uuid.UUID, body: PasswordReset
) -> UserOut:
    """Set a new password for someone else (FR-283)."""
    user = service.reset_password(db, _as_caller(admin), user_id, body.new_password)
    return UserOut.model_validate(user)


@router.put("/{user_id}/role", response_model=UserOut)
def change_role(
    db: DbSession, admin: AdminUser, user_id: uuid.UUID, body: RoleChange
) -> UserOut:
    """Promote or demote (FR-014, FR-015)."""
    user = service.change_role(db, _as_caller(admin), user_id, body.role)
    return UserOut.model_validate(user)


@router.post("/{user_id}/deactivate", response_model=UserOut)
def deactivate(db: DbSession, admin: AdminUser, user_id: uuid.UUID) -> UserOut:
    """Block the account from signing in (FR-010)."""
    user = service.set_active(db, _as_caller(admin), user_id, active=False)
    return UserOut.model_validate(user)


@router.post("/{user_id}/activate", response_model=UserOut)
def activate(db: DbSession, admin: AdminUser, user_id: uuid.UUID) -> UserOut:
    """Undo a deactivation."""
    user = service.set_active(db, _as_caller(admin), user_id, active=True)
    return UserOut.model_validate(user)
