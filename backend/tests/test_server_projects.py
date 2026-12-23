"""Projects the server owns, and their adoption by a sync (FR-293 to FR-295)."""

import io
import zipfile

from sqlalchemy import select

from app.projects.models import FileOrigin, Project, ProjectFile
from app.sources.models import SyncChange, SyncChangeKind
from app.uploads import service as uploads
from app.users.models import User
from tests.conftest import auth, write
from tests.test_sync import do_sync, live


def ana(db) -> User:
    user = db.scalar(select(User).where(User.username == "ana"))
    assert user is not None
    return user


def create(client, db, catalog, path: str, title: str | None = None):
    return client.post(
        f"/api/v1/catalogs/{catalog.id}/projects",
        headers=auth(ana(db)),
        json={"path": path, **({"title": title} if title else {})},
    )


def readme(db, project_id) -> ProjectFile:
    f = db.scalar(
        select(ProjectFile).where(
            ProjectFile.project_id == project_id,
            ProjectFile.active,
            ProjectFile.rel_path == "README.md",
        )
    )
    assert f is not None
    return f


def test_create_edit_and_read_back(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    r = create(client, db, gh_catalog, "keychains/new-tag")
    assert r.status_code == 201, r.json()
    p = r.json()
    assert (p["title"], p["server_only"], p["editable"]) == ("New tag", True, True)
    assert p["categories"] == ["keychains"]

    headers = auth(ana(db))
    saved = client.put(
        f"/api/v1/projects/{p['id']}/readme",
        headers=headers,
        json={
            "fields": {
                "title": "Ana's tag",
                "tags": ["Name", "keychain"],
                "date": "2026-12-01",
                "materials": ["PLA"],
            },
            "other_yaml": "labor_minutes: 5\ncomponents: []\n",
            "body": "A tag for **Ana**.\n\nPrint it flat.",
        },
    ).json()
    assert saved["title"] == "Ana's tag"
    assert saved["tags"] == ["keychain", "name"]
    assert saved["description"] == "A tag for Ana."
    assert saved["labor_minutes"] == "5.00"
    assert saved["declared_date"] == "2026-12-01"

    back = client.get(f"/api/v1/projects/{p['id']}/readme", headers=headers).json()
    assert back["fields"]["materials"] == ["PLA"]
    assert back["other_yaml"].startswith("labor_minutes: 5")
    assert back["body"] == "A tag for **Ana**.\n\nPrint it flat."
    assert readme(db, p["id"]).origin is FileOrigin.UPLOAD


def test_repository_projects_stay_read_only(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    ysisi = live(db, gh_catalog)["keychains/ysisi"]
    headers = auth(ana(db))
    assert (
        client.get(f"/api/v1/projects/{ysisi.id}", headers=headers).json()["editable"]
        is False
    )
    r = client.get(f"/api/v1/projects/{ysisi.id}/readme", headers=headers)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "PROJECT_IS_READ_ONLY")
    assert (
        client.delete(f"/api/v1/projects/{ysisi.id}", headers=headers).status_code
        == 409
    )


def test_paths_keep_the_invariant(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    cases = {
        "keychains/ysisi": "PROJECT_PATH_TAKEN",  # already a project
        "keychains/ysisi/inner": "PROJECT_PATH_TAKEN",  # inside one
        "keychains": "PROJECT_PATH_TAKEN",  # would contain one
        "stamps/out": "INVALID_PROJECT_PATH",  # an output folder
        "pets/.hidden": "INVALID_PROJECT_PATH",
        "../escape": "INVALID_PROJECT_PATH",
    }
    for path, code in cases.items():
        r = create(client, db, gh_catalog, path)
        assert r.json()["error"]["code"] == code, path


def test_server_only_projects_accept_readmes_and_scripts(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    p = create(client, db, gh_catalog, "gadgets/clip").json()
    headers = auth(ana(db))
    body = client.post(
        f"/api/v1/projects/{p['id']}/uploads",
        headers=headers,
        json={"filename": "README.md", "size_bytes": 20},
    )
    assert body.status_code == 201
    upload = body.json()
    client.put(
        f"/api/v1/uploads/{upload['id']}/content",
        headers={**headers, "Upload-Offset": "0"},
        content=b"---\ntitle: Clip\n---\n",
    )
    uploads.ingest(db, upload["id"])
    assert (
        client.get(f"/api/v1/projects/{p['id']}", headers=headers).json()["title"]
        == "Clip"
    )


def test_move_redirects_and_delete(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    p = create(client, db, gh_catalog, "gadgets/clip").json()
    headers = auth(ana(db))
    moved = client.patch(
        f"/api/v1/projects/{p['id']}", headers=headers, json={"path": "tools/big-clip"}
    ).json()
    assert (moved["path"], moved["title"]) == ("tools/big-clip", "Clip")
    lookup = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/projects/by-path",
        headers=headers,
        params={"path": "gadgets/clip"},
    ).json()
    assert lookup["redirect_to"] == "tools/big-clip"
    assert (
        client.delete(f"/api/v1/projects/{p['id']}", headers=headers).status_code == 204
    )
    assert "tools/big-clip" not in live(db, gh_catalog)


def test_a_sync_never_removes_a_server_only_project(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    p = create(client, db, gh_catalog, "gadgets/clip").json()
    do_sync(db, gh_catalog, repo)
    row = db.get(Project, p["origin_id"])
    assert row is not None
    db.refresh(row)
    assert (row.active, row.server_only) == (True, True)


def test_the_folder_download_is_ready_to_commit(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    p = create(client, db, gh_catalog, "gadgets/clip", "Clip").json()
    link = client.post(
        f"/api/v1/projects/{p['id']}/archive/link", headers=auth(ana(db))
    ).json()
    zf = zipfile.ZipFile(io.BytesIO(client.get(f"/api/v1{link['url']}").content))
    assert zf.namelist() == ["gadgets/clip/README.md"]
    assert zf.read("gadgets/clip/README.md") == b"---\ntitle: Clip\n---\n"


def test_a_sync_adopts_the_project_when_its_folder_arrives(
    client, db, gh_catalog, repo
):
    do_sync(db, gh_catalog, repo)
    p = create(client, db, gh_catalog, "gadgets/clip", "Clip").json()
    # The member commits the folder, with a README edited since.
    write(repo, "models/gadgets/clip/README.md", "---\ntitle: Clip v2\n---\n")
    write(repo, "models/gadgets/clip/clip.scad", "cube();")
    run = do_sync(db, gh_catalog, repo)

    row = live(db, gh_catalog)["gadgets/clip"]
    assert str(row.id) == p["origin_id"]  # the same project, same URL
    # From here on git is its history.
    assert (row.head, row.released_change) == (None, None)
    assert (row.server_only, row.title) == (False, "Clip v2")
    assert readme(db, row.id).origin is FileOrigin.GITHUB
    kinds = db.scalars(
        select(SyncChange.kind).where(SyncChange.sync_run_id == run.id)
    ).all()
    assert SyncChangeKind.ADOPTED in kinds
    assert SyncChangeKind.CREATED not in kinds
    assert "ADOPTED_README_DIFFERS" in {w["code"] for w in run.warnings}
    assert run.stats["projects_adopted"] == 1
