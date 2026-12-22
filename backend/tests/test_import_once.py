"""A hosted catalog filled once from a repository (FR-324)."""

import datetime as dt
import uuid

import pytest
import yaml
from sqlalchemy import select

from app.assets.models import CatalogAsset
from app.catalogs.models import DEFAULT_EXCLUDE, DEFAULT_OUTPUT_DIRS, Catalog
from app.projects.models import FileOrigin, ProjectFile
from app.sources import git, scheduler, sync
from app.sources.exceptions import BranchNotFoundError, RepoUnreachableError
from app.sources.models import CatalogSource, SyncRun, SyncStatus
from tests.conftest import auth, write
from tests.test_inventory import CATALOG_YAML
from tests.test_sync import copier, live

URL = "/api/v1/catalogs"
REPO = {"repo_url": "https://github.com/owner/parts", "token": "github_pat_secret"}


@pytest.fixture(autouse=True)
def github(monkeypatch):
    calls = []
    monkeypatch.setattr(git, "ls_remote", lambda *a: calls.append(a))
    return calls


@pytest.fixture
def tree(repo):
    write(
        repo,
        "catalog.yaml",
        CATALOG_YAML.replace(
            "output_dirs: [out]", "output_dirs: [out, renders]\nexclude: [drafts]"
        ),
    )
    write(repo, "models/drafts/idea/README.md", "# Idea")
    write(repo, "icons/arrow.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>")
    return repo


@pytest.fixture
def owner(make_user):
    return make_user("ana")


def create(client, owner, **extra):
    body = {"slug": "copia", "name": "Copia", "source_type": "hosted"} | extra
    return client.post(URL, headers=auth(owner), json=body)


def run(db, catalog_id: str, fetch) -> SyncRun:
    found = db.scalar(
        select(SyncRun).where(
            SyncRun.catalog_id == uuid.UUID(catalog_id),
            SyncRun.status == SyncStatus.RUNNING,
        )
    )
    assert found is not None
    sync.run_sync(db, found.id, fetch=fetch)
    db.refresh(found)
    return found


def test_a_copy_belongs_to_the_server(client, db, owner, tree):
    made = create(client, owner, import_from=REPO)
    assert made.status_code == 201, made.json()
    url = f"{URL}/{made.json()['id']}"
    headers = auth(owner)
    seen = client.get(f"{url}/import", headers=headers).json()
    assert (seen["run"]["status"], seen["has_token"]) == ("running", True)
    assert "github_pat_secret" not in str(seen)

    done = run(db, made.json()["id"], copier(tree))
    assert done.status is SyncStatus.OK, done.error
    catalog = db.get(Catalog, uuid.UUID(made.json()["id"]))
    projects = live(db, catalog)
    assert sorted(projects) == ["keychains/ysisi", "kit", "stamps/leaf"]
    for table in (ProjectFile, CatalogAsset):
        origins = set(db.scalars(select(table.origin)))
        assert origins == {FileOrigin.UPLOAD}
    assert catalog.output_dirs == ["out", "renders"]
    assert catalog.exclude == ["drafts"]

    # Nothing leads back to the repository.
    source = db.scalar(select(CatalogSource))
    assert (source.active, source.token_ciphertext) == (False, None)
    assert client.post(f"{url}/sync", headers=headers).status_code == 409
    source.last_synced_at = source.last_synced_at - dt.timedelta(days=30)
    assert scheduler.enqueue_due(db) == 0
    seen = client.get(f"{url}/import", headers=headers).json()
    assert seen["repo_full_name"] == "owner/parts"
    assert (seen["run"]["status"], seen["run"]["commit_sha"]) == ("ok", "c0ffee")
    again = client.post(f"{url}/import", headers=headers, json=REPO)
    assert again.json()["error"]["code"] == "ALREADY_IMPORTED"

    # Its texts are edited here, and its projects deleted.
    leaf = f"/api/v1/projects/{projects['stamps/leaf'].id}"
    readme = client.get(f"{leaf}/readme", headers=headers).json()
    readme["body"] = "Edited here."
    saved = client.put(f"{leaf}/readme", headers=headers, json=readme)
    assert saved.status_code == 200, saved.json()
    assert client.delete(leaf, headers=headers).status_code == 204


def test_its_prices_are_compared_with_nothing(client, db, owner, tree):
    made = create(client, owner, import_from=REPO).json()
    done = run(db, made["id"], copier(tree))
    assert done.stats["inventory_imported"] == 1
    url, headers = f"{URL}/{made['id']}", auth(owner)
    rates = client.get(f"{url}/cost-settings", headers=headers).json()
    assert rates["filament_per_kg"].startswith("24.99")
    rates["filament_per_kg"] = "30"
    saved = client.put(f"{url}/cost-settings", headers=headers, json=rates)
    assert saved.status_code == 200, saved.json()
    review = client.get(f"{url}/inventory/differences", headers=headers).json()
    assert review["differences"] == []
    text = client.get(f"{url}/inventory/catalog.yaml", headers=headers).text
    assert "# What a part costs." in text
    out = yaml.safe_load(text)
    assert out["cost"]["filament_per_kg"] == 30
    before = yaml.safe_load(CATALOG_YAML)
    assert len(out["filaments"]) == len(before["filaments"])
    assert len(out["supplies"]) == len(before["supplies"])


def test_a_wrong_address_makes_no_catalog(client, db, owner, monkeypatch):
    def refuse(_url, branch, _token):
        raise BranchNotFoundError(branch)

    monkeypatch.setattr(git, "ls_remote", refuse)
    r = create(client, owner, import_from=REPO)
    assert r.json()["error"]["code"] == "BRANCH_NOT_FOUND"
    assert db.scalar(select(Catalog)) is None
    github = {"source_type": "github", "import_from": REPO}
    assert create(client, owner, **github).status_code == 422


def test_a_failed_copy_is_tried_again(client, db, owner, tree, github):
    made = create(client, owner, import_from=REPO).json()
    url, headers = f"{URL}/{made['id']}", auth(owner)

    def broken(_source, _dest):
        raise RepoUnreachableError("no route")

    assert run(db, made["id"], broken).status is SyncStatus.FAILED
    seen = client.get(f"{url}/import", headers=headers).json()
    assert seen["run"]["error_code"] == "REPO_UNREACHABLE"
    assert client.get(url, headers=headers).json()["project_count"] == 0

    # Without a token, the one saved then is used.
    again = {"repo_url": REPO["repo_url"]}
    r = client.post(f"{url}/import", headers=headers, json=again)
    assert r.status_code == 202, r.json()
    assert github[-1][2] == "github_pat_secret"
    twice = client.post(f"{url}/import", headers=headers, json=again)
    assert twice.json()["error"]["code"] == "SYNC_ALREADY_RUNNING"
    assert run(db, made["id"], copier(tree)).status is SyncStatus.OK


def test_only_an_empty_hosted_catalog_and_its_owner(client, db, owner, make_user, tree):
    made = create(client, owner).json()
    url, headers = f"{URL}/{made['id']}", auth(owner)
    assert client.get(f"{url}/import", headers=headers).json() is None
    synced = create(client, owner, slug="sincronizado", source_type="github").json()
    editor = make_user("bea")
    client.post(f"{url}/members", headers=headers, json={"username": "bea"})

    def code(where: str, who) -> str:
        r = client.post(f"{where}/import", headers=auth(who), json=REPO)
        return r.json().get("error", {}).get("code", "")

    assert code(url, editor) == "NOT_CATALOG_OWNER"
    assert code(url, make_user("eve")) == "CATALOG_NOT_FOUND"
    assert code(f"{URL}/{synced['id']}", owner) == "IMPORT_NEEDS_HOSTED"

    # A project made while the copy is on its way is left alone.
    assert code(url, owner) == ""
    client.post(f"{url}/projects", headers=headers, json={"path": "mine"})
    late = run(db, made["id"], copier(tree))
    assert late.error_code == "CATALOG_NOT_EMPTY"
    assert list(live(db, db.get(Catalog, uuid.UUID(made["id"])))) == ["mine"]
    assert code(url, owner) == "CATALOG_NOT_EMPTY"


def test_what_was_deleted_here_does_not_come_back_with_it(client, db, owner, tree):
    made = create(client, owner).json()
    url, headers = f"{URL}/{made['id']}", auth(owner)
    old = client.post(
        f"{url}/projects", headers=headers, json={"path": "stamps/leaf"}
    ).json()
    client.delete(f"/api/v1/projects/{old['id']}", headers=headers)
    client.post(f"{url}/import", headers=headers, json=REPO)
    assert run(db, made["id"], copier(tree)).status is SyncStatus.OK
    leaf = live(db, db.get(Catalog, uuid.UUID(made["id"])))["stamps/leaf"]
    assert str(leaf.id) != old["id"]
    assert leaf.description == "A leaf stamp."


def test_only_what_was_chosen_is_copied(client, db, owner, tree):
    some = REPO | {"parts": ["filaments", "supplies", "icons"]}
    made = create(client, owner, import_from=some).json()
    url, headers = f"{URL}/{made['id']}", auth(owner)
    done = run(db, made["id"], copier(tree))
    assert done.status is SyncStatus.OK, done.error
    assert [w["code"] for w in done.warnings if "PROJECT" in w["code"]] == []
    catalog = db.get(Catalog, uuid.UUID(made["id"]))
    assert live(db, catalog) == {}
    assert set(db.scalars(select(CatalogAsset.rel_path))) == {"arrow.svg"}
    assert (catalog.exclude, catalog.output_dirs) == (
        DEFAULT_EXCLUDE,
        DEFAULT_OUTPUT_DIRS,
    )

    def get(path: str):
        return client.get(f"{url}/{path}", headers=headers).json()

    assert len(get("filaments")) == 1
    assert len(get("supplies")) == len(yaml.safe_load(CATALOG_YAML)["supplies"])
    assert get("cost-settings")["filament_per_kg"] is None
    assert get("import")["parts"] == ["icons", "filaments", "supplies"]
    # A project made here afterwards works as in any hosted catalog.
    r = client.post(f"{url}/projects", headers=headers, json={"path": "mine"})
    assert r.status_code == 201, r.json()


def test_the_choice_must_make_sense(client, db, owner, tree):
    nothing = create(client, owner, import_from=REPO | {"parts": []})
    assert nothing.status_code == 422
    assert create(client, owner, import_from=REPO | {"parts": ["x"]}).status_code == 422
    # Projects need the folders they were read with.
    made = create(client, owner, import_from=REPO | {"parts": ["projects"]}).json()
    run(db, made["id"], copier(tree))
    catalog = db.get(Catalog, uuid.UUID(made["id"]))
    assert len(live(db, catalog)) == 3
    assert catalog.exclude == ["drafts"]
    assert db.scalar(select(CatalogAsset)) is None
    url = f"{URL}/{made['id']}/filaments"
    assert client.get(url, headers=auth(owner)).json() == []
