"""Fonts and icons, from a sync and added on the server.

FR-103 to FR-112 and FR-296 to FR-298.
"""

from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.assets import derive, service as assets
from app.assets.models import CatalogAsset
from app.projects.models import FileOrigin
from app.users.models import User
from tests.conftest import auth
from tests.test_sync import do_sync

TTF = b"\x00\x01\x00\x00" + b"font-bytes"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><circle r="4"/></svg>'


def put(root: Path, rel: str, data: bytes) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def ana(db) -> User:
    user = db.scalar(select(User).where(User.username == "ana"))
    assert user is not None
    return user


def add(client, db, catalog, tree: str, path: str, data: bytes, **params):  # noqa: PLR0913, PLR0917
    return client.post(
        f"/api/v1/catalogs/{catalog.id}/assets/{tree}",
        headers={**auth(ana(db)), "content-type": "application/octet-stream"},
        params={"path": path, **params},
        content=data,
    )


@pytest.fixture
def trees(repo: Path) -> Path:
    put(repo, "fonts/Chewy/Chewy-Regular.ttf", TTF + b"chewy")
    put(repo, "fonts/Chewy/OFL.txt", b"not a licence name")
    put(repo, "fonts/Chewy/LICENSE", b"SIL OPEN FONT LICENSE Version 1.1")
    put(repo, "fonts/Saira/SairaCondensed-Bold.ttf", TTF + b"saira-b")
    put(repo, "fonts/Saira/SairaCondensed-Light.ttf", TTF + b"saira-l")
    put(repo, "icons/social/instagram.svg", SVG)
    put(
        repo,
        "icons/social/README.md",
        b"---\ntags: [Brand]\nsource: x.test\n---\n\nLogos.",
    )
    put(repo, "icons/broken.svg", b"not svg at all")
    return repo


def test_names_and_flattening() -> None:
    assert derive.font_name("SairaCondensed-Bold.ttf") == ("Saira Condensed", "Bold")
    assert derive.font_name("Oxanium.otf") == ("Oxanium", "Regular")
    cats = derive.flatten_categories(["A/B/only.ttf", "Fam/x.ttf", "Fam/y.ttf"])
    assert cats == {"A/B/only.ttf": [], "Fam/x.ttf": ["Fam"], "Fam/y.ttf": ["Fam"]}


def test_a_sync_imports_both_trees(client, db, gh_catalog, trees):
    run = do_sync(db, gh_catalog, trees)
    assert run.stats["assets_imported"] == 6
    assert "ASSET_CONTENT_INVALID" in {w["code"] for w in run.warnings}
    headers = auth(ana(db))

    fonts = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/fonts", headers=headers
    ).json()
    by_name = {f["name"]: f for f in fonts["fonts"]}
    chewy = by_name["Chewy-Regular.ttf"]
    assert (chewy["family"], chewy["categories"]) == ("Chewy", [])  # packaging folder
    assert chewy["license"]["label"] == "SIL OFL"
    assert by_name["SairaCondensed-Bold.ttf"]["categories"] == ["Saira"]

    icons = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/icons", headers=headers
    ).json()
    assert [i["title"] for i in icons["icons"]] == ["Instagram"]
    social = next(f for f in icons["folders"] if f["path"] == "social")
    assert (social["tags"], social["source"], social["description"]) == (
        ["brand"],
        "x.test",
        "Logos.",
    )


def test_added_on_the_server_survives_a_sync(client, db, gh_catalog, trees):
    do_sync(db, gh_catalog, trees)
    r = add(client, db, gh_catalog, "icons", "tools/hammer.svg", SVG + b"<!--h-->")
    assert (r.status_code, r.json()["outcome"]) == (201, "created")
    assert r.json()["asset"]["origin"] == "upload"
    do_sync(db, gh_catalog, trees)
    paths = {
        a.rel_path
        for a in db.scalars(
            select(CatalogAsset).where(
                CatalogAsset.catalog_id == gh_catalog.id, CatalogAsset.active
            )
        )
    }
    assert "tools/hammer.svg" in paths


def test_the_repository_catching_up_adopts_or_reports(client, db, gh_catalog, trees):
    do_sync(db, gh_catalog, trees)
    same = add(client, db, gh_catalog, "icons", "tools/hammer.svg", SVG).json()
    differs = add(client, db, gh_catalog, "icons", "tools/saw.svg", SVG + b" ").json()
    put(trees, "icons/tools/hammer.svg", SVG)
    put(trees, "icons/tools/saw.svg", SVG + b"<!--other-->")
    run = do_sync(db, gh_catalog, trees)

    hammer = db.get(CatalogAsset, same["asset"]["id"])
    saw = db.get(CatalogAsset, differs["asset"]["id"])
    assert hammer is not None
    assert saw is not None
    db.refresh(hammer)
    db.refresh(saw)
    assert hammer.origin is FileOrigin.GITHUB
    assert saw.origin is FileOrigin.UPLOAD
    assert "ASSET_UPLOAD_SHADOWS_REPOSITORY_FILE" in {w["code"] for w in run.warnings}


def test_add_rules(client, db, gh_catalog, trees):
    do_sync(db, gh_catalog, trees)
    cases = [
        ("icons", "social/instagram.svg", SVG + b" ", {}, "ASSET_FROM_REPOSITORY"),
        ("icons", "x/readme.txt", b"hi", {}, "ASSET_TYPE_NOT_ALLOWED"),
        ("fonts", "a.svg", SVG, {}, "ASSET_TYPE_NOT_ALLOWED"),
        ("fonts", "fake.ttf", b"<html>", {}, "ASSET_CONTENT_INVALID"),
        ("icons", "evil.svg", b"<html>", {}, "ASSET_CONTENT_INVALID"),
        ("icons", "../up.svg", SVG, {}, "INVALID_UPLOAD_PATH"),
    ]
    for tree, path, data, params, code in cases:
        r = add(client, db, gh_catalog, tree, path, data, **params)
        assert r.json()["error"]["code"] == code, path
    assert (
        add(client, db, gh_catalog, "icons", "social/instagram.svg", SVG).json()[
            "outcome"
        ]
        == "unchanged"
    )
    add(client, db, gh_catalog, "fonts", "Mine-Bold.ttf", TTF)
    again = add(client, db, gh_catalog, "fonts", "Mine-Bold.ttf", TTF + b"v2")
    assert again.json()["error"]["code"] == "ASSET_EXISTS"
    replaced = add(
        client, db, gh_catalog, "fonts", "Mine-Bold.ttf", TTF + b"v2", replace="true"
    )
    assert replaced.json()["outcome"] == "replaced"


def test_served_inline_without_scripts_and_deleted(client, db, gh_catalog, trees):
    do_sync(db, gh_catalog, trees)
    asset = add(
        client, db, gh_catalog, "icons", "a.svg", SVG + b"<script>x()</script>"
    ).json()
    headers = auth(ana(db))
    got = client.get(f"/api/v1/assets/{asset['asset']['id']}/content", headers=headers)
    assert got.headers["content-type"].startswith("image/svg+xml")
    assert "default-src 'none'" in got.headers["content-security-policy"]
    assert got.headers["x-content-type-options"] == "nosniff"

    stranger = client.get(
        f"/api/v1/assets/{asset['asset']['id']}/content",
        headers=auth(_other(db)),
    )
    assert stranger.status_code == 404  # FR-112

    assert (
        client.delete(
            f"/api/v1/assets/{asset['asset']['id']}", headers=headers
        ).status_code
        == 204
    )
    repo_icon = db.scalar(
        select(CatalogAsset).where(CatalogAsset.rel_path == "social/instagram.svg")
    )
    assert repo_icon is not None
    r = client.delete(f"/api/v1/assets/{repo_icon.id}", headers=headers)
    assert r.json()["error"]["code"] == "ASSET_FROM_REPOSITORY"


def _other(db) -> User:
    user = User(username="bo", email="bo@example.test", password_hash="x")
    db.add(user)
    db.flush()
    return user


def test_icon_import_is_locked_to_the_cdn(client, db, gh_catalog, trees, monkeypatch):
    do_sync(db, gh_catalog, trees)
    headers = auth(ana(db))
    bad = client.post(
        f"/api/v1/catalogs/{gh_catalog.id}/icons/import",
        headers=headers,
        json={"url": "https://evil.test/x.svg", "folder": "social"},
    )
    assert bad.status_code == 422

    def fake_get(url, **_kw):
        return httpx.Response(200, content=SVG, request=httpx.Request("GET", url))

    monkeypatch.setattr(assets.httpx, "get", fake_get)
    names = [
        client.post(
            f"/api/v1/catalogs/{gh_catalog.id}/icons/import",
            headers=headers,
            json={
                "url": "https://cdn.svgapi.com/v1/x/Map%20Pin.svg",
                "folder": "social",
            },
        ).json()
        for _ in range(2)
    ]
    # Identical bytes still get a new name: an import never overwrites.
    assert [n["asset"]["rel_path"] for n in names] == [
        "social/map-pin.svg",
        "social/map-pin-1.svg",
    ]
