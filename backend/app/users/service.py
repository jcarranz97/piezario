"""Account administration (FR-010, FR-013 to FR-015, FR-282, FR-283)."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit_log import service as audit_log
from app.dependencies import CallerInfo
from app.handles import check_not_reserved, handle_owner
from app.users.exceptions import (
    EmailTakenError,
    LockoutProtectionError,
    UsernameTakenError,
    UserNotFoundError,
)
from app.users.models import User, UserRole
from app.users.passwords import check_password_policy
from app.users.schemas import ProfileUpdate, UserCreate
from app.users.security import hash_password


def get_user(db: Session, user_id: uuid.UUID) -> User:
    """Fetch a user or raise ``UserNotFoundError``."""
    user = db.get(User, user_id)
    if user is None:
        raise UserNotFoundError(user_id)
    return user


def find_by_login(db: Session, login: str) -> User | None:
    """FR-003: match a username or an email, case-insensitively."""
    login = login.strip().lower()
    return db.scalar(
        select(User).where(
            (func.lower(User.username) == login) | (func.lower(User.email) == login)
        )
    )


def list_users(db: Session, limit: int, offset: int) -> tuple[list[User], int]:
    """Every account, active first, then by username."""
    total = db.scalar(select(func.count()).select_from(User)) or 0
    users = db.scalars(
        select(User)
        .order_by(User.active.desc(), func.lower(User.username))
        .limit(limit)
        .offset(offset)
    ).all()
    return list(users), total


def create_user(db: Session, caller: CallerInfo, data: UserCreate) -> User:
    """FR-282. The admin chooses the initial password."""
    check_password_policy(data.password)
    check_not_reserved(data.username)
    if handle_owner(db, data.username) is not None:
        raise UsernameTakenError(data.username)
    if db.scalar(select(User.id).where(func.lower(User.email) == data.email.lower())):
        raise EmailTakenError(data.email)

    user = User(
        username=data.username,
        email=data.email,
        password_hash=hash_password(data.password),
        display_name=data.display_name,
        role=data.role,
    )
    db.add(user)
    db.flush()
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        action="USER_CREATED",
        target_type="user",
        target_id=user.id,
        details={"username": user.username, "role": user.role.value},
    )
    db.commit()
    return user


def reset_password(
    db: Session, caller: CallerInfo, user_id: uuid.UUID, new_password: str
) -> User:
    """FR-283. No email flow: the admin hands the new password over."""
    check_password_policy(new_password)
    user = get_user(db, user_id)
    user.password_hash = hash_password(new_password)
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        action="PASSWORD_RESET",
        target_type="user",
        target_id=user.id,
    )
    db.commit()
    return user


def _other_active_admins(db: Session, user_id: uuid.UUID) -> int:
    """Count active admins other than ``user_id``, locking their rows.

    The lock serializes two concurrent demotions so they cannot both
    pass the check and leave no admin.
    """
    rows = db.scalars(
        select(User.id)
        .where(User.role == UserRole.ADMIN, User.active, User.id != user_id)
        .with_for_update()
    ).all()
    return len(rows)


def change_role(
    db: Session, caller: CallerInfo, user_id: uuid.UUID, role: UserRole
) -> User:
    """FR-014, FR-015."""
    user = get_user(db, user_id)
    if user.role == role:
        return user
    if (
        user.role is UserRole.ADMIN
        and user.active
        and _other_active_admins(db, user.id) == 0
    ):
        raise LockoutProtectionError
    previous = user.role
    user.role = role
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        action="ROLE_CHANGED",
        target_type="user",
        target_id=user.id,
        details={"from": previous.value, "to": role.value},
    )
    db.commit()
    return user


def set_active(
    db: Session, caller: CallerInfo, user_id: uuid.UUID, *, active: bool
) -> User:
    """FR-010 deactivation, and its reversal. Guards the last admin."""
    user = get_user(db, user_id)
    if user.active == active:
        return user
    if (
        not active
        and user.role is UserRole.ADMIN
        and _other_active_admins(db, user.id) == 0
    ):
        raise LockoutProtectionError
    user.active = active
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        action="USER_DEACTIVATED" if not active else "USER_REACTIVATED",
        target_type="user",
        target_id=user.id,
    )
    db.commit()
    return user


def update_profile(db: Session, user: User, data: ProfileUpdate) -> User:
    """A user's own display name and locale. Not audited: not consequential."""
    fields = data.model_dump(exclude_unset=True)
    if "display_name" in fields:
        name = (fields["display_name"] or "").strip()
        user.display_name = name or None
    if fields.get("preferred_locale"):
        user.preferred_locale = fields["preferred_locale"]
    db.commit()
    return user
