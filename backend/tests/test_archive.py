"""Projects put away and brought back (FR-325)."""

from sqlalchemy import select

from app.audit_log.models import AuditLog
from tests.conftest import auth, write
from tests.test_server_projects import ana
from tests.test_sync import do_sync, live


def test_an_archived_project_is_hidden_and_still_there(
    client, db, gh_catalog, repo, make_user
):
    do_sync(db, gh_catalog, repo)
    headers = auth(ana(db))
    grid = f"/api/v1/catalogs/{gh_catalog.id}/projects"
    tag = live(db, gh_catalog)["keychains/ysisi"]
    url = f"/api/v1/projects/{tag.id}"

    def paths(**params) -> tuple[list[str], int, list[str]]:
        page = client.get(grid, headers=headers, params=params).json()
        return (
            sorted(p["path"] for p in page["items"]),
            page["archived_count"],
            [c["value"] for c in page["facets"]["categories"]],
        )

    def files() -> list[str]:
        r = client.get(f"/api/v1/catalogs/{gh_catalog.id}/lab/files", headers=headers)
        return [f["name"] for f in r.json()]

    everything = ["keychains/ysisi", "kit", "stamps/leaf"]
    assert paths() == (everything, 0, ["keychains", "stamps"])
    assert files() == ["plate.3mf", "ysisi.stl"]

    # A repository's project, which cannot be edited here.
    r = client.put(f"{url}/archived", headers=headers, json={"archived": True})
    assert (r.status_code, r.json()["archived"]) == (200, True)
    assert paths() == (["kit", "stamps/leaf"], 1, ["stamps"])
    assert paths(search="ysisi")[0] == []
    assert paths(archived=True) == (everything, 1, ["keychains", "stamps"])
    assert files() == []
    assert client.get(url, headers=headers).json()["files"]
    found = client.get(
        f"{grid}/by-path", headers=headers, params={"path": "keychains/ysisi"}
    ).json()
    assert found["project"]["archived"] is True

    # A sync that changes it leaves it where it was put.
    write(repo, "models/keychains/ysisi/README.md", "# Changed\n\nNew text.")
    do_sync(db, gh_catalog, repo)
    db.refresh(tag)
    assert tag.archived_at is not None
    assert tag.active

    # Archiving it twice is one entry in the log.
    client.put(f"{url}/archived", headers=headers, json={"archived": True})
    client.put(f"{url}/archived", headers=headers, json={"archived": False})
    assert paths() == (everything, 0, ["keychains", "stamps"])
    log = db.scalars(
        select(AuditLog.action)
        .where(AuditLog.action.like("PROJECT_%ARCHIVED"))
        .order_by(AuditLog.created_at)
    ).all()
    assert log == ["PROJECT_ARCHIVED", "PROJECT_UNARCHIVED"]

    stranger = auth(make_user("eve"))
    r = client.put(f"{url}/archived", headers=stranger, json={"archived": True})
    assert r.status_code == 404
