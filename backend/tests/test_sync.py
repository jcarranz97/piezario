"""Syncing a repository tree into projects (FR-040 to FR-046, FR-220)."""

import shutil
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.catalogs.models import Catalog
from app.jobs import worker
from app.jobs.models import Job, JobStatus
from app.projects.models import FileOrigin, Project, ProjectFile, ProjectPathHistory
from app.sources import service, sync
from app.sources.exceptions import SourceTokenInvalidError
from app.sources.models import (
    CatalogSource,
    SyncChange,
    SyncChangeKind,
    SyncRun,
    SyncStatus,
)
from tests.conftest import STL, auth, write


def copier(tree: Path) -> Callable[[CatalogSource, Path], str]:
    def fetch(_source: CatalogSource, dest: Path) -> str:
        shutil.copytree(tree, dest)
        return "c0ffee"

    return fetch


def do_sync(db: Session, catalog: Catalog, tree: Path) -> SyncRun:
    run = service.start_sync(db, catalog.id, trigger="manual", requested_by=None)
    db.commit()
    sync.run_sync(db, run.id, fetch=copier(tree))
    db.refresh(run)
    return run


def live(db: Session, catalog: Catalog) -> dict[str, Project]:
    return {
        p.path: p
        for p in db.scalars(
            select(Project).where(Project.catalog_id == catalog.id, Project.active)
        )
    }


def changes(db: Session, run: SyncRun) -> list[tuple[str, str | None, str | None]]:
    return sorted(
        (c.kind.value, c.previous_path, c.new_path)
        for c in db.scalars(select(SyncChange).where(SyncChange.sync_run_id == run.id))
    )


def test_first_sync_imports_everything(db, gh_catalog, repo, file_store):
    run = do_sync(db, gh_catalog, repo)
    assert run.status is SyncStatus.OK, run.error
    assert run.commit_sha == "c0ffee"
    projects = live(db, gh_catalog)
    assert sorted(projects) == ["keychains/ysisi", "kit", "stamps/leaf"]

    ysisi = projects["keychains/ysisi"]
    assert ysisi.title == "Ysisi nametag"
    assert ysisi.tags == ["keychain", "name"]
    assert ysisi.capabilities == ["printable"]
    assert projects["stamps/leaf"].description == "A leaf stamp."
    assert projects["kit"].capabilities == ["kit"]

    files = {
        f.rel_path: f
        for f in db.scalars(
            select(ProjectFile).where(ProjectFile.project_id == ysisi.id)
        )
    }
    assert set(files) == {"README.md", "ysisi.stl", "cover.png", "out/plate.3mf"}
    assert files["out/plate.3mf"].is_output
    assert all(f.origin is FileOrigin.GITHUB for f in files.values())
    assert ysisi.cover_file_id == files["cover.png"].id
    assert (file_store / files["ysisi.stl"].storage_key).read_text() == STL + "ysisi"

    assert run.stats["projects_created"] == 3
    # leaf has only a script; the kit prints nothing itself.
    [warning] = run.warnings
    assert warning["code"] == "PROJECTS_WITHOUT_PRINTABLE_FILES"
    assert warning["details"] == {"count": 1}
    db.refresh(gh_catalog)
    assert gh_catalog.project_count == 3
    assert gh_catalog.file_count == 7

    source = db.scalar(
        select(CatalogSource).where(CatalogSource.catalog_id == gh_catalog.id)
    )
    assert source is not None
    assert source.last_status is SyncStatus.OK
    assert source.last_commit_sha == "c0ffee"


def test_identical_files_are_stored_once(db, gh_catalog, repo, file_store):
    write(repo, "models/stamps/leaf/copy.stl", STL + "ysisi")
    do_sync(db, gh_catalog, repo)
    blobs = [p for p in file_store.rglob("*") if p.is_file()]
    hashes = set(db.scalars(select(ProjectFile.content_hash)))
    assert len(blobs) == len(hashes)


def test_resync_reports_only_what_changed(db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    unchanged = do_sync(db, gh_catalog, repo)
    assert changes(db, unchanged) == []
    assert unchanged.stats["projects_unchanged"] == 3

    write(repo, "models/stamps/leaf/README.md", "---\ntitle: Maple\n---\nNew.")
    (repo / "models/keychains/ysisi/cover.png").unlink()
    run = do_sync(db, gh_catalog, repo)
    assert changes(db, run) == [
        ("updated", None, "keychains/ysisi"),
        ("updated", None, "stamps/leaf"),
    ]
    projects = live(db, gh_catalog)
    assert projects["stamps/leaf"].title == "Maple"
    assert projects["keychains/ysisi"].cover_file_id is None


def test_a_renamed_folder_is_a_move(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    before = live(db, gh_catalog)["keychains/ysisi"]
    (repo / "models/keychains/ysisi").rename(repo / "models/keychains/ysisi-2026")
    run = do_sync(db, gh_catalog, repo)

    assert run.status is SyncStatus.OK, run.error
    assert changes(db, run) == [("moved", "keychains/ysisi", "keychains/ysisi-2026")]
    after = live(db, gh_catalog)["keychains/ysisi-2026"]
    assert after.id == before.id
    assert (
        db.scalar(
            select(ProjectPathHistory.path).where(
                ProjectPathHistory.project_id == after.id
            )
        )
        == "keychains/ysisi"
    )

    owner = db.scalar(select(Catalog).where(Catalog.id == gh_catalog.id))
    assert owner is not None
    from app.catalogs.models import CatalogMember
    from app.users.models import User

    ana = db.scalar(
        select(User)
        .join(CatalogMember, CatalogMember.user_id == User.id)
        .where(CatalogMember.catalog_id == gh_catalog.id)
    )
    old = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/projects/by-path",
        headers=auth(ana),
        params={"path": "keychains/ysisi"},
    ).json()
    assert old == {"project": None, "redirect_to": "keychains/ysisi-2026"}


def test_a_vanished_folder_is_removed_then_revived(db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    leaf_id = live(db, gh_catalog)["stamps/leaf"].id
    moved = repo.parent / "leaf-aside"
    (repo / "models/stamps/leaf").rename(moved)
    run = do_sync(db, gh_catalog, repo)
    assert changes(db, run) == [("removed", "stamps/leaf", None)]
    removed = db.get(Project, leaf_id)
    assert removed is not None
    assert not removed.active  # FR-045: marked, never deleted

    moved.rename(repo / "models/stamps/leaf")
    do_sync(db, gh_catalog, repo)
    assert live(db, gh_catalog)["stamps/leaf"].id == leaf_id


def test_an_ambiguous_rename_waits_for_a_person(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    old_id = live(db, gh_catalog)["keychains/ysisi"].id
    folder = repo / "models/keychains/ysisi"
    folder.rename(repo / "models/keychains/ysisi-v2")
    # Two of four files changed: half the content in common.
    write(repo, "models/keychains/ysisi-v2/README.md", "---\ntitle: V2\n---\n")
    write(repo, "models/keychains/ysisi-v2/ysisi.stl", STL + "v2")
    run = do_sync(db, gh_catalog, repo)

    assert changes(db, run) == [
        ("suspected_move", "keychains/ysisi", "keychains/ysisi-v2")
    ]
    projects = live(db, gh_catalog)
    assert projects["keychains/ysisi"].id == old_id  # both rows survive
    new_id = projects["keychains/ysisi-v2"].id

    # A later sync holds the question open rather than removing the old row.
    again = do_sync(db, gh_catalog, repo)
    assert changes(db, again) == []
    assert "keychains/ysisi" in live(db, gh_catalog)

    from app.users.models import User

    ana = db.scalar(select(User).where(User.username == "ana"))
    review = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/sync-review", headers=auth(ana)
    ).json()
    [pending] = review["awaiting_review"]
    response = client.post(
        f"/api/v1/sync-changes/{pending['id']}/confirm-move", headers=auth(ana)
    )
    assert response.json()["kind"] == "moved"

    projects = live(db, gh_catalog)
    assert sorted(projects) == ["keychains/ysisi-v2", "kit", "stamps/leaf"]
    merged = projects["keychains/ysisi-v2"]
    assert merged.id == old_id  # the old identity, now at the new path
    assert merged.title == "V2"
    retired = db.get(Project, new_id)
    assert retired is not None
    assert not retired.active
    files = db.scalars(
        select(ProjectFile.rel_path).where(
            ProjectFile.project_id == old_id, ProjectFile.active
        )
    ).all()
    assert sorted(files) == ["README.md", "cover.png", "out/plate.3mf", "ysisi.stl"]
    assert (
        client.post(
            f"/api/v1/sync-changes/{pending['id']}/confirm-move", headers=auth(ana)
        ).json()["error"]["code"]
        == "SYNC_CHANGE_NOT_FOUND"
    )


def test_rejecting_a_suspected_move_removes_the_old_project(
    client, db, gh_catalog, repo
):
    do_sync(db, gh_catalog, repo)
    old_id = live(db, gh_catalog)["keychains/ysisi"].id
    (repo / "models/keychains/ysisi").rename(repo / "models/keychains/other")
    write(repo, "models/keychains/other/README.md", "different")
    write(repo, "models/keychains/other/ysisi.stl", "different")
    do_sync(db, gh_catalog, repo)
    change = db.scalar(
        select(SyncChange).where(SyncChange.kind == SyncChangeKind.SUSPECTED_MOVE)
    )
    assert change is not None

    from app.users.models import User

    ana = db.scalar(select(User).where(User.username == "ana"))
    rejected = client.post(
        f"/api/v1/sync-changes/{change.id}/reject-move", headers=auth(ana)
    )
    assert rejected.status_code == 200, rejected.json()
    assert sorted(live(db, gh_catalog)) == ["keychains/other", "kit", "stamps/leaf"]
    old = db.get(Project, old_id)
    assert old is not None
    assert not old.active


def test_a_failed_fetch_leaves_the_catalog_as_it_was(db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    before = sorted(live(db, gh_catalog))

    def refuse(_source: CatalogSource, _dest: Path) -> str:
        raise SourceTokenInvalidError

    run = service.start_sync(db, gh_catalog.id, trigger="manual", requested_by=None)
    db.commit()
    sync.run_sync(db, run.id, fetch=refuse)
    db.refresh(run)
    assert run.status is SyncStatus.FAILED
    assert run.error_code == "SOURCE_TOKEN_INVALID"
    assert sorted(live(db, gh_catalog)) == before
    source = db.scalar(
        select(CatalogSource).where(CatalogSource.catalog_id == gh_catalog.id)
    )
    assert source is not None
    assert source.last_status is SyncStatus.FAILED
    assert source.last_error is not None
    assert "token" in source.last_error


def test_a_crash_while_applying_rolls_everything_back(
    db, gh_catalog, repo, monkeypatch
):
    do_sync(db, gh_catalog, repo)
    before = {p: (r.id, r.title) for p, r in live(db, gh_catalog).items()}
    write(repo, "models/stamps/leaf/README.md", "---\ntitle: Changed\n---\n")
    (repo / "models/kit").rename(repo.parent / "kit-aside")

    real = sync._sync_files  # noqa: SLF001 — wrapping it to inject a crash
    calls = {"n": 0}

    def explode(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("disk on fire")
        return real(*args, **kwargs)

    monkeypatch.setattr(sync, "_sync_files", explode)
    run = do_sync(db, gh_catalog, repo)
    assert run.status is SyncStatus.FAILED
    assert run.error_code == "SYNC_FAILED"
    db.expire_all()
    assert {p: (r.id, r.title) for p, r in live(db, gh_catalog).items()} == before


def test_the_worker_runs_a_queued_sync(client, db, gh_catalog, repo, monkeypatch):
    monkeypatch.setattr(sync, "fetch_from_github", copier(repo))
    from app.users.models import User

    ana = db.scalar(select(User).where(User.username == "ana"))
    started = client.post(f"/api/v1/catalogs/{gh_catalog.id}/sync", headers=auth(ana))
    assert started.status_code == 202
    again = client.post(f"/api/v1/catalogs/{gh_catalog.id}/sync", headers=auth(ana))
    assert again.json()["error"]["code"] == "SYNC_ALREADY_RUNNING"

    assert worker.run_one(db)
    job = db.scalar(select(Job))
    assert job is not None
    assert job.status is JobStatus.DONE
    polled = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/syncs/{started.json()['sync_id']}",
        headers=auth(ana),
    ).json()
    assert polled["status"] == "ok"
    assert polled["stats"]["projects_created"] == 3
    assert not worker.run_one(db)


def test_worker_sees_the_migrated_schema(engine: Engine) -> None:
    from app.jobs.worker import schema_is_current

    with engine.connect() as conn:
        assert schema_is_current(conn)
