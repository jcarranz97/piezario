import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit_log.models import ActionChannel, AuditLog
from app.bootstrap import InsecureConfigurationError, check_secrets, ensure_admin
from app.config import (
    INSECURE_ADMIN_PASSWORD,
    INSECURE_SECRET_KEY,
    INSECURE_SOURCE_TOKEN_KEY,
    Settings,
)
from app.users.models import User, UserRole
from app.users.security import verify_password


def make_settings(**overrides) -> Settings:
    values = {
        "DEBUG": False,
        "SECRET_KEY": "a-real-secret",
        "SOURCE_TOKEN_KEY": "a-real-token-key",
        "DEFAULT_ADMIN_PASSWORD": "a-real-password",
        "DEFAULT_ADMIN_USERNAME": "admin",
        "DEFAULT_ADMIN_EMAIL": "admin@example.test",
    }
    values.update(overrides)
    return Settings(**values)


def test_placeholder_secret_refused_outside_debug():
    with pytest.raises(InsecureConfigurationError, match="SECRET_KEY"):
        check_secrets(make_settings(SECRET_KEY=INSECURE_SECRET_KEY))


def test_placeholder_admin_password_refused_outside_debug():
    with pytest.raises(InsecureConfigurationError, match="DEFAULT_ADMIN_PASSWORD"):
        check_secrets(make_settings(DEFAULT_ADMIN_PASSWORD=INSECURE_ADMIN_PASSWORD))


def test_placeholder_source_token_key_refused_outside_debug():
    with pytest.raises(InsecureConfigurationError, match="SOURCE_TOKEN_KEY"):
        check_secrets(make_settings(SOURCE_TOKEN_KEY=INSECURE_SOURCE_TOKEN_KEY))


def test_placeholders_allowed_in_debug():
    check_secrets(
        make_settings(
            DEBUG=True,
            SECRET_KEY=INSECURE_SECRET_KEY,
            DEFAULT_ADMIN_PASSWORD=INSECURE_ADMIN_PASSWORD,
        )
    )


def test_ensure_admin_creates_once_and_audits(db: Session):
    settings = make_settings()
    admin = ensure_admin(db, settings)

    assert admin is not None
    assert admin.role == UserRole.ADMIN
    assert verify_password("a-real-password", admin.password_hash)

    entry = db.scalar(select(AuditLog).where(AuditLog.target_id == admin.id))
    assert entry is not None
    assert entry.action == "USER_CREATED"
    assert entry.channel == ActionChannel.SYSTEM

    assert ensure_admin(db, settings) is None
    admins = db.scalars(select(User).where(User.role == UserRole.ADMIN)).all()
    assert len(admins) == 1


def test_ensure_admin_does_not_hijack_existing_username(db: Session):
    db.add(
        User(
            username="ADMIN",
            email="someone@example.test",
            password_hash="x",
            role=UserRole.USER,
        )
    )
    db.flush()

    assert ensure_admin(db, make_settings()) is None
    user = db.scalar(select(User).where(User.email == "someone@example.test"))
    assert user is not None
    assert user.role == UserRole.USER
