"""Uploading files into projects (FR-050, FR-054, FR-060, NFR-009)."""

import datetime as dt
import io
import stat
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import select

from app.config import settings
from app.jobs.models import Job
from app.projects.models import FileOrigin, Project, ProjectFile
from app.uploads import service as uploads
from app.uploads.archive import unpack
from app.uploads.exceptions import ArchiveUnsafeError
from app.uploads.models import Upload, UploadStatus
from app.users.models import User
from tests.conftest import STL, auth
from tests.test_sync import do_sync, live


def ana(db) -> User:
    user = db.scalar(select(User).where(User.username == "ana"))
    assert user is not None
    return user


def project(db, catalog, path: str) -> Project:
    return live(db, catalog)[path]


def send(  # noqa: PLR0913, PLR0917
    client, db, headers, project_id, name: str, data: bytes, *, target="", chunk=None
):
    """Upload ``data`` in chunks and run the ingest job."""
    created = client.post(
        f"/api/v1/projects/{project_id}/uploads",
        headers=headers,
        json={"filename": name, "size_bytes": len(data), "target_dir": target},
    )
    assert created.status_code == 201, created.json()
    body = created.json()
    step = chunk or body["chunk_bytes"]
    offset = body["received_bytes"]
    while offset < len(data):
        part = data[offset : offset + step]
        r = client.put(
            f"/api/v1/uploads/{body['id']}/content",
            headers={**headers, "Upload-Offset": str(offset)},
            content=part,
        )
        assert r.status_code == 200, r.json()
        body = r.json()
        offset = body["received_bytes"]
    assert body["status"] == "processing"
    uploads.ingest(db, body["id"])
    return client.get(f"/api/v1/uploads/{body['id']}", headers=headers).json()


def files_of(db, p: Project) -> dict[str, ProjectFile]:
    return {
        f.rel_path: f
        for f in db.scalars(
            select(ProjectFile).where(
                ProjectFile.project_id == p.id, ProjectFile.active
            )
        )
    }


def zipped(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_chunked_upload_makes_a_project_printable(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    leaf = project(db, gh_catalog, "stamps/leaf")
    assert leaf.capabilities == ["parametric"]
    data = b"3mf-" * 5000

    done = send(
        client, db, auth(ana(db)), leaf.id, "leaf.3mf", data, target="out", chunk=7000
    )

    assert done["status"] == "done"
    assert done["result"]["files"] == ["out/leaf.3mf"]
    db.refresh(leaf)
    f = files_of(db, leaf)["out/leaf.3mf"]
    assert (f.origin, f.is_output, f.size_bytes) == (FileOrigin.UPLOAD, True, len(data))
    assert leaf.capabilities == ["printable", "parametric"]
    assert not uploads.storage.staging_path(done["id"]).exists()
    # A later sync keeps the badge the upload earned.
    do_sync(db, gh_catalog, repo)
    db.refresh(leaf)
    assert "printable" in leaf.capabilities


def test_resume_after_a_dropped_connection(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    leaf = project(db, gh_catalog, "stamps/leaf")
    headers = auth(ana(db))
    body = {"filename": "leaf.stl", "size_bytes": 10, "target_dir": ""}
    first = client.post(
        f"/api/v1/projects/{leaf.id}/uploads", headers=headers, json=body
    ).json()
    client.put(
        f"/api/v1/uploads/{first['id']}/content",
        headers={**headers, "Upload-Offset": "0"},
        content=b"01234",
    )
    # Asking again for the same file resumes it.
    again = client.post(
        f"/api/v1/projects/{leaf.id}/uploads", headers=headers, json=body
    ).json()
    assert (again["id"], again["received_bytes"]) == (first["id"], 5)
    # A chunk from the wrong place says where to continue.
    wrong = client.put(
        f"/api/v1/uploads/{first['id']}/content",
        headers={**headers, "Upload-Offset": "0"},
        content=b"01234",
    )
    assert wrong.status_code == 409
    assert wrong.json()["error"]["details"]["received_bytes"] == 5
    last = client.put(
        f"/api/v1/uploads/{first['id']}/content",
        headers={**headers, "Upload-Offset": "5"},
        content=b"56789",
    ).json()
    assert last["status"] == "processing"
    assert db.scalar(select(Job).where(Job.kind == "ingest_upload")) is not None


@pytest.mark.parametrize(
    ("name", "size", "code", "status"),
    [
        ("README.md", 10, "CATALOG_IS_READ_ONLY", 409),
        ("tweak.py", 10, "CATALOG_IS_READ_ONLY", 409),
        ("setup.exe", 10, "EXTENSION_NOT_ALLOWED", 415),
        ("../x.stl", 10, "INVALID_UPLOAD_PATH", 422),
        (".hidden.stl", 10, "INVALID_UPLOAD_PATH", 422),
        ("big.stl", 10**12, "FILE_TOO_LARGE", 413),
    ],
)
def test_refusals(client, db, gh_catalog, repo, name, size, code, status):  # noqa: PLR0913, PLR0917
    do_sync(db, gh_catalog, repo)
    leaf = project(db, gh_catalog, "stamps/leaf")
    r = client.post(
        f"/api/v1/projects/{leaf.id}/uploads",
        headers=auth(ana(db)),
        json={"filename": name, "size_bytes": size},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (status, code)


def test_strangers_cannot_upload_or_see_uploads(
    client, db, gh_catalog, repo, make_user
):
    do_sync(db, gh_catalog, repo)
    leaf = project(db, gh_catalog, "stamps/leaf")
    mine = client.post(
        f"/api/v1/projects/{leaf.id}/uploads",
        headers=auth(ana(db)),
        json={"filename": "a.stl", "size_bytes": 3},
    ).json()
    eve = auth(make_user("eve"))
    assert (
        client.post(
            f"/api/v1/projects/{leaf.id}/uploads",
            headers=eve,
            json={"filename": "a.stl", "size_bytes": 3},
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/uploads/{mine['id']}", headers=eve).status_code == 404


def test_an_upload_wins_over_the_repository_copy(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    ysisi = project(db, gh_catalog, "keychains/ysisi")
    headers = auth(ana(db))
    done = send(client, db, headers, ysisi.id, "ysisi.stl", (STL + "mine").encode())
    assert done["result"]["replaced"] == ["ysisi.stl"]
    assert files_of(db, ysisi)["ysisi.stl"].origin is FileOrigin.UPLOAD

    run = do_sync(db, gh_catalog, repo)
    assert files_of(db, ysisi)["ysisi.stl"].origin is FileOrigin.UPLOAD
    assert "UPLOAD_SHADOWS_REPOSITORY_FILE" in {w["code"] for w in run.warnings}

    # Deleting the upload lets the next sync bring the repository's back.
    upload_id = files_of(db, ysisi)["ysisi.stl"].id
    assert (
        client.delete(f"/api/v1/files/{upload_id}", headers=headers).status_code == 204
    )
    do_sync(db, gh_catalog, repo)
    assert files_of(db, ysisi)["ysisi.stl"].origin is FileOrigin.GITHUB


def test_repository_files_cannot_be_deleted(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    ysisi = project(db, gh_catalog, "keychains/ysisi")
    readme = files_of(db, ysisi)["README.md"]
    r = client.delete(f"/api/v1/files/{readme.id}", headers=auth(ana(db)))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "FILE_NOT_DELETABLE")


def test_a_zip_expands_into_the_project(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    leaf = project(db, gh_catalog, "stamps/leaf")
    data = zipped(
        {
            "parts/leaf.stl": (STL + "leaf").encode(),
            "out/plate.3mf": b"3mf",
            "photo.jpg": b"jpg",
            "notes.md": b"# belongs in git",
            "__MACOSX/parts/._leaf.stl": b"junk",
            ".DS_Store": b"junk",
        }
    )
    done = send(client, db, auth(ana(db)), leaf.id, "leaf-files.zip", data)

    assert done["status"] == "done"
    assert sorted(done["result"]["files"]) == [
        "out/plate.3mf",
        "parts/leaf.stl",
        "photo.jpg",
    ]
    assert done["result"]["skipped"] == ["notes.md"]
    db.refresh(leaf)
    assert files_of(db, leaf)["out/plate.3mf"].is_output
    # No cover before; the uploaded photo becomes it.
    assert leaf.cover_file_id == files_of(db, leaf)["photo.jpg"].id


def test_an_unsafe_zip_fails_the_upload(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    leaf = project(db, gh_catalog, "stamps/leaf")
    done = send(
        client,
        db,
        auth(ana(db)),
        leaf.id,
        "evil.zip",
        zipped({"../../escape.stl": b"x"}),
    )
    assert (done["status"], done["error_code"]) == ("failed", "ARCHIVE_UNSAFE")
    assert "escape.stl" not in str(files_of(db, leaf))


def test_abandoned_uploads_expire(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    leaf = project(db, gh_catalog, "stamps/leaf")
    body = client.post(
        f"/api/v1/projects/{leaf.id}/uploads",
        headers=auth(ana(db)),
        json={"filename": "slow.stl", "size_bytes": 100},
    ).json()
    upload = db.get(Upload, body["id"])
    assert upload is not None
    upload.updated_at = upload.updated_at - dt.timedelta(
        seconds=settings.UPLOAD_ABANDONED_AFTER_SECONDS + 60
    )
    db.flush()
    assert uploads.expire_abandoned(db) == 1
    assert upload.status is UploadStatus.CANCELLED


# --- The archive hardening itself (NFR-009) --------------------------------


def _zip_file(tmp_path: Path, build) -> Path:
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        build(zf)
    return path


@pytest.mark.parametrize(
    "name", ["../up.stl", "/abs.stl", "C:/drive.stl", "dir\\win.stl", "a/../../b.stl"]
)
def test_unpack_rejects_escaping_names(tmp_path, name):
    archive = _zip_file(tmp_path, lambda zf: zf.writestr(name, b"x"))
    with pytest.raises(ArchiveUnsafeError):
        unpack(archive, tmp_path / "out", lambda _n: True)


def test_unpack_rejects_symlinks(tmp_path):
    def build(zf: zipfile.ZipFile) -> None:
        info = zipfile.ZipInfo("link.stl")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")

    with pytest.raises(ArchiveUnsafeError):
        unpack(_zip_file(tmp_path, build), tmp_path / "out", lambda _n: True)


def test_unpack_rejects_a_bomb(tmp_path):
    archive = _zip_file(
        tmp_path, lambda zf: zf.writestr("zeros.stl", b"\0" * (8 * 1024**2))
    )
    with pytest.raises(ArchiveUnsafeError, match="expands"):
        unpack(archive, tmp_path / "out", lambda _n: True)


def test_unpack_caps_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MAX_ARCHIVE_ENTRIES", 3)
    archive = _zip_file(
        tmp_path, lambda zf: [zf.writestr(f"{i}.stl", b"x") for i in range(4)]
    )
    with pytest.raises(ArchiveUnsafeError, match="entries"):
        unpack(archive, tmp_path / "out", lambda _n: True)


def test_unpack_rejects_garbage(tmp_path):
    path = tmp_path / "not.zip"
    path.write_bytes(b"not a zip")
    with pytest.raises(ArchiveUnsafeError):
        unpack(path, tmp_path / "out", lambda _n: True)


# --- Same name, same bytes ---------------------------------------------------


def sha(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def test_check_says_new_identical_or_replaces(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    ysisi = project(db, gh_catalog, "keychains/ysisi")
    repo_stl = (repo / "models/keychains/ysisi/ysisi.stl").read_bytes()
    r = client.post(
        f"/api/v1/projects/{ysisi.id}/uploads/check",
        headers=auth(ana(db)),
        json={
            "files": [
                {"filename": "ysisi.stl", "sha256": sha(repo_stl)},
                {"filename": "ysisi.stl", "sha256": sha(b"other")},
                {"filename": "plate.3mf", "target_dir": "out", "sha256": sha(b"x")},
                {"filename": "new.3mf", "sha256": sha(b"x")},
            ]
        },
    )
    assert r.status_code == 200
    got = [(c["rel_path"], c["status"], c["existing_origin"]) for c in r.json()]
    assert got == [
        ("ysisi.stl", "identical", "github"),
        ("ysisi.stl", "replaces", "github"),
        ("out/plate.3mf", "replaces", "github"),
        ("new.3mf", "new", None),
    ]


def test_a_checksum_mismatch_fails_the_upload(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    leaf = project(db, gh_catalog, "stamps/leaf")
    headers = auth(ana(db))
    body = client.post(
        f"/api/v1/projects/{leaf.id}/uploads",
        headers=headers,
        json={"filename": "leaf.stl", "size_bytes": 4, "sha256": sha(b"good")},
    ).json()
    client.put(
        f"/api/v1/uploads/{body['id']}/content",
        headers={**headers, "Upload-Offset": "0"},
        content=b"evil",
    )
    uploads.ingest(db, body["id"])
    done = client.get(f"/api/v1/uploads/{body['id']}", headers=headers).json()
    assert (done["status"], done["error_code"]) == ("failed", "UPLOAD_CORRUPTED")
    assert "leaf.stl" not in files_of(db, leaf)


def test_identical_files_in_an_archive_are_left_alone(client, db, gh_catalog, repo):
    do_sync(db, gh_catalog, repo)
    ysisi = project(db, gh_catalog, "keychains/ysisi")
    repo_stl = (repo / "models/keychains/ysisi/ysisi.stl").read_bytes()
    done = send(
        client,
        db,
        auth(ana(db)),
        ysisi.id,
        "bundle.zip",
        zipped({"ysisi.stl": repo_stl, "extra.stl": b"solid x"}),
    )
    assert done["result"]["unchanged"] == ["ysisi.stl"]
    assert done["result"]["files"] == ["extra.stl"]
    assert files_of(db, ysisi)["ysisi.stl"].origin is FileOrigin.GITHUB
