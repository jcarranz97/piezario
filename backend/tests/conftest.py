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
def file_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own empty file store and work directory."""
    from app.config import settings

    store = tmp_path / "store"
    work = tmp_path / "work"
    store.mkdir()
    work.mkdir()
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(store))
    monkeypatch.setattr(settings, "WORK_DIR", str(work))
    return store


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


# --- A GitHub-backed catalog and its repository tree ------------------------

STL = "solid x\nendsolid x\n"


def write(root: Path, rel: str, text: str = "x") -> None:
    """Write a file into a fixture tree, creating its folders."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A catalog repository: catalog.yaml plus a models tree."""
    root = tmp_path / "repo"
    write(root, "catalog.yaml", "models_dir: models\noutput_dirs: [out]\n")
    write(
        root,
        "models/keychains/ysisi/README.md",
        "---\ntitle: Ysisi nametag\ntags: [Name, keychain]\n---\n\nA tag.",
    )
    write(root, "models/keychains/ysisi/ysisi.stl", STL + "ysisi")
    write(root, "models/keychains/ysisi/cover.png", "png-ysisi")
    write(root, "models/keychains/ysisi/out/plate.3mf", "3mf-ysisi")
    write(root, "models/stamps/leaf/leaf.py", "print('leaf')")
    write(root, "models/stamps/leaf/README.md", "# Leaf\n\nA leaf stamp.")
    write(root, "models/kit/README.md", "---\ncomponents: [{model: a, qty: 1}]\n---\n")
    return root


@pytest.fixture
def gh_catalog(client, db: Session, make_user):
    """A GitHub catalog owned by `ana`, with a linked source row."""
    from app.catalogs.models import Catalog
    from app.sources.models import CatalogSource

    owner = make_user("ana")
    body = client.post(
        "/api/v1/catalogs",
        headers=auth(owner),
        json={"slug": "piezas", "name": "Piezas", "source_type": "github"},
    ).json()
    db.add(
        CatalogSource(
            catalog_id=body["id"],
            repo_url="https://github.com/owner/catalog.git",
            repo_full_name="owner/catalog",
        )
    )
    db.flush()
    found = db.get(Catalog, body["id"])
    assert found is not None
    return found
