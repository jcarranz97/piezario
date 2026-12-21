"""Signed downloads, project archives and slice summaries."""

import io
import time
import zipfile

import pytest
from sqlalchemy import select

from app.config import settings
from app.downloads import signing
from app.downloads.exceptions import DownloadLinkInvalidError
from app.slices import service as slices
from app.slices.extract import parse
from app.slices.models import SliceSummary
from app.users.models import User
from tests.conftest import auth, write
from tests.test_sync import do_sync, live

SLICE_INFO = """<?xml version="1.0" encoding="UTF-8"?>
<config>
  <plate>
    <metadata key="printer_model_id" value="C12"/>
    <metadata key="nozzle_diameters" value="0.4"/>
    <metadata key="prediction" value="2502"/>
    <metadata key="weight" value="13.11"/>
    <metadata key="support_used" value="false"/>
    <filament id="1" type="PLA" color="#EC008CFF" used_m="3.55" used_g="10.75"/>
    <filament id="2" type="PLA" color="#FFFFFF" used_m="0.78" used_g="2.36"/>
  </plate>
  <plate>
    <metadata key="prediction" value="498"/>
    <metadata key="weight" value="1.89"/>
    <filament id="1" type="PLA" color="#EC008C" used_m="0.6" used_g="1.89"/>
  </plate>
</config>"""


def ana(db) -> User:
    user = db.scalar(select(User).where(User.username == "ana"))
    assert user is not None
    return user


def threemf(slice_info: str | None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("3D/3dmodel.model", "<model/>")
        if slice_info is not None:
            zf.writestr("Metadata/slice_info.config", slice_info)
    return buf.getvalue()


def test_parse_sums_plates_and_merges_slots():
    s = parse(SLICE_INFO)
    assert (s.sliced, s.plates, float(s.grams or 0), s.seconds) == (True, 2, 15.0, 3000)
    assert (s.printer, s.nozzle, s.supports) == ("C12", "0.4", False)
    assert s.filaments == [
        {"slot": 1, "type": "PLA", "color": "#EC008C", "grams": 12.64, "metres": 0.6},
        {"slot": 2, "type": "PLA", "color": "#FFFFFF", "grams": 2.36, "metres": 0.78},
    ]
    assert parse("<config/>").sliced is False


def test_file_link_serves_without_a_session_and_expires(
    client, db, gh_catalog, repo, monkeypatch
):
    do_sync(db, gh_catalog, repo)
    ysisi = live(db, gh_catalog)["keychains/ysisi"]
    stl = next(
        f
        for f in client.get(
            f"/api/v1/projects/{ysisi.id}", headers=auth(ana(db))
        ).json()["files"]
        if f["name"] == "ysisi.stl"
    )

    link = client.post(f"/api/v1/files/{stl['id']}/link", headers=auth(ana(db))).json()
    assert link["url"].startswith("/files/signed/")
    r = client.get(f"/api/v1{link['url']}")
    assert r.status_code == 200
    assert r.content.endswith(b"ysisi")
    assert "attachment" in r.headers["content-disposition"]

    tampered = link["url"][:-3] + ("AAA" if not link["url"].endswith("AAA") else "BBB")
    assert client.get(f"/api/v1{tampered}").status_code == 410
    token = link["url"].rsplit("/", 1)[-1]
    with pytest.raises(DownloadLinkInvalidError):
        signing.verify(token, "archive")  # a file link never opens an archive
    monkeypatch.setattr(time, "time", lambda: link_expiry(link) + 1)
    assert client.get(f"/api/v1{link['url']}").status_code == 410


def link_expiry(link) -> float:
    from datetime import datetime

    return datetime.fromisoformat(link["expires_at"]).timestamp()


def test_links_are_for_members_only(client, db, gh_catalog, repo, make_user):
    do_sync(db, gh_catalog, repo)
    ysisi = live(db, gh_catalog)["keychains/ysisi"]
    eve = auth(make_user("eve"))
    assert (
        client.post(
            f"/api/v1/projects/{ysisi.id}/archive/link", headers=eve
        ).status_code
        == 404
    )
    assert client.post(f"/api/v1/projects/{ysisi.id}/archive/link").status_code == 401


def test_public_api_url_makes_links_absolute(client, db, gh_catalog, repo, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_API_URL", "http://api.example.lan/api/v1/")
    do_sync(db, gh_catalog, repo)
    ysisi = live(db, gh_catalog)["keychains/ysisi"]
    link = client.post(
        f"/api/v1/projects/{ysisi.id}/archive/link", headers=auth(ana(db))
    ).json()
    assert link["url"].startswith("http://api.example.lan/api/v1/projects/archive/")


def test_archive_holds_every_file_and_goes_stale_on_change(
    client, db, gh_catalog, repo
):
    do_sync(db, gh_catalog, repo)
    ysisi = live(db, gh_catalog)["keychains/ysisi"]
    link = client.post(
        f"/api/v1/projects/{ysisi.id}/archive/link", headers=auth(ana(db))
    ).json()
    assert link["filename"] == "keychains-ysisi.zip"

    r = client.get(f"/api/v1{link['url']}")
    assert r.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(zf.namelist()) == [
        "keychains-ysisi/README.md",
        "keychains-ysisi/cover.png",
        "keychains-ysisi/out/plate.3mf",
        "keychains-ysisi/ysisi.stl",
    ]
    assert zf.read("keychains-ysisi/cover.png") == b"png-ysisi"

    write(repo, "models/keychains/ysisi/extra.stl", "solid extra")
    do_sync(db, gh_catalog, repo)
    assert client.get(f"/api/v1{link['url']}").status_code == 410


def test_archive_over_the_ceiling_is_refused(client, db, gh_catalog, repo, monkeypatch):
    monkeypatch.setattr(settings, "MAX_ARCHIVE_DOWNLOAD_BYTES", 10)
    do_sync(db, gh_catalog, repo)
    ysisi = live(db, gh_catalog)["keychains/ysisi"]
    r = client.post(f"/api/v1/projects/{ysisi.id}/archive/link", headers=auth(ana(db)))
    assert (r.status_code, r.json()["error"]["code"]) == (413, "ARCHIVE_TOO_LARGE")


def test_slices_are_summarised_once_and_shown(client, db, gh_catalog, repo):
    (repo / "models/keychains/ysisi/out/plate.3mf").write_bytes(threemf(SLICE_INFO))
    (repo / "models/stamps/leaf/leaf.3mf").write_bytes(threemf(None))
    (repo / "models/stamps/leaf/broken.3mf").write_bytes(b"not a zip")
    do_sync(db, gh_catalog, repo)

    assert slices.queue_if_pending(db) is True
    assert slices.queue_if_pending(db) is False  # one job at a time
    assert slices.run_batch(db) == 3
    assert slices.run_batch(db) == 0

    files = {
        f["rel_path"]: f
        for p in ("keychains/ysisi", "stamps/leaf")
        for f in client.get(
            f"/api/v1/projects/{live(db, gh_catalog)[p].id}", headers=auth(ana(db))
        ).json()["files"]
    }
    plate = files["out/plate.3mf"]["slice"]
    assert (plate["sliced"], plate["grams"], plate["seconds"]) == (
        True,
        "15.0000",
        3000,
    )
    assert [f["color"] for f in plate["filaments"]] == ["#EC008C", "#FFFFFF"]
    assert files["leaf.3mf"]["slice"]["sliced"] is False
    assert files["broken.3mf"]["slice"]["error"] == "not a readable .3mf"
    assert files["ysisi.stl"]["slice"] is None

    # The same bytes elsewhere are copied, not re-read.
    (repo / "models/stamps/leaf/copy.3mf").write_bytes(threemf(SLICE_INFO))
    do_sync(db, gh_catalog, repo)
    slices.run_batch(db)
    hashes = db.scalars(select(SliceSummary.content_hash)).all()
    assert len(hashes) == 4
