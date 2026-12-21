"""Browsing projects and reading files, through the membership gate."""

from sqlalchemy import select

from app.projects.models import ProjectFile
from app.users.models import User
from tests.conftest import auth, write
from tests.test_sync import do_sync


def ana(db) -> User:
    user = db.scalar(select(User).where(User.username == "ana"))
    assert user is not None
    return user


def test_grid_filters_search_and_facets(client, db, gh_catalog, repo):
    write(repo, "models/stamps/leaf/leaf.scad", "cube();")
    do_sync(db, gh_catalog, repo)
    url = f"/api/v1/catalogs/{gh_catalog.id}/projects"
    headers = auth(ana(db))

    page = client.get(url, headers=headers).json()
    assert page["total"] == 3
    paths = [p["path"] for p in page["items"]]
    assert sorted(paths) == ["keychains/ysisi", "kit", "stamps/leaf"]
    facets = page["facets"]
    assert {f["value"]: f["count"] for f in facets["categories"]} == {
        "keychains": 1,
        "stamps": 1,
    }
    assert {f["value"] for f in facets["capabilities"]} == {
        "printable",
        "parametric",
        "editable",
        "kit",
    }

    def paths_for(**params):
        return [
            p["path"]
            for p in client.get(url, headers=headers, params=params).json()["items"]
        ]

    assert paths_for(category="stamps") == ["stamps/leaf"]
    assert paths_for(tag="Keychain") == ["keychains/ysisi"]
    assert paths_for(capability=["parametric", "editable"]) == ["stamps/leaf"]
    assert paths_for(capability=["parametric", "kit"]) == []
    assert paths_for(search="nametag") == ["keychains/ysisi"]
    assert paths_for(search="100%") == []

    card = next(p for p in page["items"] if p["path"] == "keychains/ysisi")
    assert card["has_printable_files"] is True
    assert card["cover_file_id"] is not None


def test_detail_groups_files_and_strangers_get_404(
    client, db, gh_catalog, repo, make_user
):
    do_sync(db, gh_catalog, repo)
    headers = auth(ana(db))
    lookup = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/projects/by-path",
        headers=headers,
        params={"path": "keychains/ysisi"},
    ).json()
    project = lookup["project"]
    # FR-083: by kind, output files last.
    assert [f["rel_path"] for f in project["files"]] == [
        "ysisi.stl",
        "cover.png",
        "README.md",
        "out/plate.3mf",
    ]
    assert project["body"] == "A tag."
    assert (
        client.get(f"/api/v1/projects/{project['id']}", headers=headers).status_code
        == 200
    )

    eve = make_user("eve")
    assert (
        client.get(f"/api/v1/projects/{project['id']}", headers=auth(eve)).json()[
            "error"
        ]["code"]
        == "PROJECT_NOT_FOUND"
    )
    file_id = project["files"][0]["id"]
    assert (
        client.get(f"/api/v1/files/{file_id}/content", headers=auth(eve)).status_code
        == 404
    )
    missing = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/projects/by-path",
        headers=headers,
        params={"path": "nope"},
    )
    assert missing.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_file_content_inline_vs_attachment(client, db, gh_catalog, repo):
    write(
        repo, "models/keychains/ysisi/evil.svg", "<svg><script>alert(1)</script></svg>"
    )
    do_sync(db, gh_catalog, repo)
    headers = auth(ana(db))
    files = {f.rel_path: f for f in db.scalars(select(ProjectFile))}

    svg = client.get(f"/api/v1/files/{files['evil.svg'].id}/content", headers=headers)
    assert svg.headers["content-type"] == "image/svg+xml"
    assert svg.headers["content-disposition"].startswith("inline")
    assert "sandbox" in svg.headers["content-security-policy"]
    assert svg.headers["x-content-type-options"] == "nosniff"

    stl = client.get(f"/api/v1/files/{files['ysisi.stl'].id}/content", headers=headers)
    assert (
        stl.headers["content-disposition"] == "attachment; filename*=UTF-8''ysisi.stl"
    )
    assert stl.text.startswith("solid x")

    forced = client.get(
        f"/api/v1/files/{files['cover.png'].id}/content",
        headers=headers,
        params={"download": True},
    )
    assert forced.headers["content-disposition"].startswith("attachment")
    readme = client.get(
        f"/api/v1/files/{files['README.md'].id}/content", headers=headers
    )
    assert readme.headers["content-type"].startswith("text/plain")
