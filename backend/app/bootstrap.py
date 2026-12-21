"""Startup checks and the first admin account (FR-009, NFR-013)."""

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit_log import service as audit_log
from app.audit_log.models import ActionChannel
from app.config import (
    INSECURE_ADMIN_PASSWORD,
    INSECURE_SECRET_KEY,
    INSECURE_SOURCE_TOKEN_KEY,
    Settings,
)
from app.users.models import User, UserRole
from app.users.security import hash_password

logger = logging.getLogger(__name__)


class InsecureConfigurationError(RuntimeError):
    """Raised when a placeholder secret is used outside debug mode."""


def check_secrets(settings: Settings) -> None:
    """Refuse to start with a placeholder secret unless DEBUG is on."""
    if settings.DEBUG:
        return
    insecure = []
    if settings.SECRET_KEY == INSECURE_SECRET_KEY:
        insecure.append("SECRET_KEY")
    if settings.SOURCE_TOKEN_KEY == INSECURE_SOURCE_TOKEN_KEY:
        insecure.append("SOURCE_TOKEN_KEY")
    if settings.DEFAULT_ADMIN_PASSWORD == INSECURE_ADMIN_PASSWORD:
        insecure.append("DEFAULT_ADMIN_PASSWORD")
    if insecure:
        names = ", ".join(insecure)
        msg = f"Refusing to start: {names} still set to the placeholder value."
        raise InsecureConfigurationError(msg)


def ensure_admin(db: Session, settings: Settings) -> User | None:
    """Create the default admin if no admin exists yet.

    Returns the created user, or ``None`` when an admin already exists.
    Safe to run on every start.
    """
    existing = db.scalar(
        select(User.id).where(User.role == UserRole.ADMIN, User.active).limit(1)
    )
    if existing is not None:
        return None

    taken = db.scalar(
        select(User.id).where(
            func.lower(User.username) == settings.DEFAULT_ADMIN_USERNAME.lower()
        )
    )
    if taken is not None:
        logger.warning(
            "No active admin, and username %r is taken by a non-admin; "
            "not creating one.",
            settings.DEFAULT_ADMIN_USERNAME,
        )
        return None

    admin = User(
        username=settings.DEFAULT_ADMIN_USERNAME,
        email=settings.DEFAULT_ADMIN_EMAIL,
        password_hash=hash_password(settings.DEFAULT_ADMIN_PASSWORD),
        role=UserRole.ADMIN,
    )
    db.add(admin)
    db.flush()
    audit_log.record(
        db,
        actor_user_id=None,
        channel=ActionChannel.SYSTEM,
        action="USER_CREATED",
        target_type="user",
        target_id=admin.id,
        details={"reason": "default admin bootstrap"},
    )
    db.commit()
    logger.info("Created default admin %r", admin.username)
    return admin
