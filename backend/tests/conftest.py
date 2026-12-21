"""Fixtures: a real PostgreSQL, migrated by Alembic, rolled back per test."""

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.database import get_db
from app.main import create_app

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://piezario:piezario@localhost:5433/piezario_test",
)
BACKEND_DIR = Path(__file__).resolve().parent.parent


def alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture(scope="session")
def engine() -> Generator[Engine]:
    cfg = alembic_config(TEST_DATABASE_URL)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    eng = create_engine(TEST_DATABASE_URL)
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Generator[Session]:
    """A session inside a transaction that is rolled back after the test.

    ``join_transaction_mode`` lets code under test call ``commit()``
    without escaping the outer transaction.
    """
    connection = engine.connect()
    outer = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def client(db: Session) -> Generator[TestClient]:
    app = create_app(run_lifespan=False)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client


# --- Users and sessions ------------------------------------------------------

PASSWORD = "secret-pass-1"


@pytest.fixture(autouse=True)
def _reset_login_limiter() -> None:
    from app.auth.router import login_limiter

    login_limiter.reset()


@pytest.fixture
def make_user(db: Session):
    """Create a user directly; returns a factory."""
    from app.users.models import User, UserRole
    from app.users.security import hash_password

    hashed = hash_password(PASSWORD)

    def factory(username: str, *, admin: bool = False, active: bool = True) -> User:
        user = User(
            username=username,
            email=f"{username}@example.test",
            password_hash=hashed,
            role=UserRole.ADMIN if admin else UserRole.USER,
            active=active,
        )
        db.add(user)
        db.flush()
        return user

    return factory


def auth(user) -> dict[str, str]:
    """Bearer header for ``user``, as the frontend sends it."""
    from app.auth.tokens import create_access_token

    return {"Authorization": f"Bearer {create_access_token(user.id)}"}
