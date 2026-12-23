"""Project versions, pushing them and purging them (FR-326 to FR-339)."""

import datetime as dt
import hashlib
import io
import uuid
import zipfile
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, update

from app import storage
from app.audit_log.models import AuditLog
from app.models import utcnow
from app.projects.models import Project, ProjectFile
from app.slicing.service import referenced
from app.uploads import service as uploads
from app.uploads.models import Upload
from app.versions import history, push as pushing
from app.versions.models import ProjectVersion, ProjectVersionFile
from tests.conftest import auth

README = b"---\ntitle: Robot duck\ncover: front.png\n---\n\nA duck."
FILES = {
    "README.md": README,
    "duck.py": b"beak = 1\nprint(beak)\n",
    "duck.3mf": b"heavy one",
    "front.png": b"png",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def world(client, db, make_user):
    """A hosted catalog, its owner and a token of theirs, and shortcuts."""
    ana = make_user("ana")
    session = auth(ana)
    catalog = client.post(
        "/api/v1/catalogs",
        headers=session,
        json={"slug": "taller", "name": "Taller", "source_type": "hosted"},
    ).json()
    made = client.post("/api/v1/tokens", headers=session, json={"name": "laptop"})
    token = {"Authorization": f"Bearer {made.json()['token']}"}
    base = f"/api/v1/catalogs/{catalog['id']}"

    def send(data: bytes) -> dict:
        opened = client.post(
            f"{base}/blobs",
            headers=token,
            json={"sha256": sha(data), "size_bytes": len(data)},
        )
        assert opened.status_code == 201, opened.text
        up = opened.json()
        for at in range(up["received_bytes"], len(data), 4):
            up = client.put(
                f"/api/v1/uploads/{up['id']}/content",
                headers=token | {"Upload-Offset": str(at)},
                content=data[at : at + 4],
            ).json()
        return up

    def push(content: dict[str, bytes], version=0, project=None, **extra):
        hashes = [sha(d) for d in content.values()]
        lacking = client.post(
            f"{base}/blobs/missing", headers=token, json={"hashes": hashes}
        ).json()["missing"]
        for data in {d for d in content.values() if sha(d) in lacking}:
            assert send(data)["status"] == "done"
        renames = extra.pop("renames", {})
        where = {"project_id": project} if project else {"path": "ducks/robot"}
        body = {
            "base": version,
            "message": "Wider beak",
            "files": [
                {"path": p, "sha256": sha(d), "renamed_from": renames.get(p)}
                for p, d in content.items()
            ],
        }
        return client.post(f"{base}/push", headers=token, json=where | body | extra)

    def versions(project: str) -> list[dict]:
        page = client.get(f"/api/v1/projects/{project}/versions", headers=session)
        assert page.status_code == 200, page.text
        return page.json()["items"]

    def files(project: str) -> dict[str, str]:
        db.expire_all()
        return {
            f.rel_path: f.content_hash
            for f in history.current_files(db, uuid.UUID(project))
        }

    return SimpleNamespace(
        ana=ana,
        session=session,
        token=token,
        base=base,
        catalog=catalog,
        send=send,
        push=push,
        versions=versions,
        files=files,
    )


def _one(world) -> str:
    made = world.push(FILES)
    assert made.status_code == 201, made.text
    return made.json()["project_id"]


# --- every change makes one ---------------------------------------------------


def test_every_way_of_changing_a_project_makes_one_version(client, db, world):
    made = client.post(
        f"{world.base}/projects", headers=world.session, json={"path": "tag"}
    ).json()
    pid, url = made["id"], f"/api/v1/projects/{made['id']}"
    assert made["version"] == 1

    readme = client.get(f"{url}/readme", headers=world.session).json()
    readme["body"] = "A tag."
    saved = client.put(f"{url}/readme", headers=world.session, json=readme)
    assert saved.json()["version"] == 2

    up = client.post(
        f"{url}/uploads",
        headers=world.session,
        json={"filename": "tag.stl", "size_bytes": 3},
    ).json()
    client.put(
        f"/api/v1/uploads/{up['id']}/content",
        headers=world.session | {"Upload-Offset": "0"},
        content=b"stl",
    )
    uploads.ingest(db, uuid.UUID(up["id"]))

    client.put(f"{url}/pricing", headers=world.session, json={"markup_percent": 50})
    client.patch(url, headers=world.session, json={"path": "tags/tag"})
    f = db.scalar(select(ProjectFile).where(ProjectFile.rel_path == "tag.stl"))
    client.delete(f"/api/v1/files/{f.id}", headers=world.session)

    rows = world.versions(pid)
    assert [r["event"] for r in rows[::-1]] == [
        "create",
        "readme",
        "upload",
        "price",
        "move",
        "delete",
    ]
    assert [r["number"] for r in rows] == [6, 5, 4, 3, 2, 1]
    assert {(r["author"], r["channel"]) for r in rows} == {("ana", "web")}
    assert rows[3]["changes"]["added"] == ["tag.stl"]
    assert rows[0]["changes"]["removed"] == ["tag.stl"]
    assert (rows[1]["path"], rows[2]["path"]) == ("tags/tag", "tag")
    # The current version is what the project holds, always.
    last = client.get(f"{url}/versions/6", headers=world.session).json()
    assert {x["path"]: x["sha256"] for x in last["listing"]} == world.files(pid)

    # Saving what is already there changes nothing.
    same = client.get(f"{url}/readme", headers=world.session).json()
    client.put(f"{url}/readme", headers=world.session, json=same)
    assert len(world.versions(pid)) == 6


def test_a_repositorys_projects_have_none(client, db, gh_catalog, repo):
    from tests.test_sync import do_sync, live

    do_sync(db, gh_catalog, repo)
    p = live(db, gh_catalog)["keychains/ysisi"]
    owner = db.get(Project, p.id)
    assert owner.version is None
    assert db.scalar(select(func.count()).select_from(ProjectVersion)) == 0


# --- pushing ------------------------------------------------------------------


def test_a_push_makes_a_project_and_then_versions_of_it(client, db, world):
    pid = _one(world)
    detail = client.get(f"/api/v1/projects/{pid}", headers=world.session).json()
    assert (detail["title"], detail["version"]) == ("Robot duck", 1)
    # The README names its cover, which came in the same push.
    cover = db.get(ProjectFile, uuid.UUID(detail["cover_file_id"]))
    assert cover.rel_path == "front.png"

    script = b"beak = 2\nprint(beak)\n"
    changed = FILES | {"duck.py": script}
    lacking = client.post(
        f"{world.base}/blobs/missing",
        headers=world.token,
        json={"hashes": [sha(d) for d in changed.values()]},
    ).json()
    assert lacking == {"missing": [sha(script)]}  # and nothing else is sent
    second = world.push(changed, 1, pid)
    assert (second.status_code, second.json()["version"]) == (201, 2)
    assert second.json()["changes"]["changed"] == ["duck.py"]
    (latest, first) = world.versions(pid)
    assert (latest["message"], latest["channel"]) == ("Wider beak", "cli")
    assert sorted(first["changes"]["added"]) == sorted(FILES)

    same = world.push(changed, 2, pid)
    assert (same.status_code, same.json()["created"]) == (200, False)
    assert same.json()["version"] == 2
    log = db.scalars(select(AuditLog).where(AuditLog.action == "PROJECT_PUSHED")).all()
    assert [x.channel.value for x in log] == ["cli", "cli"]


def test_a_push_from_an_old_version_changes_nothing(client, world):
    pid = _one(world)
    url = f"/api/v1/projects/{pid}/readme"
    readme = client.get(url, headers=world.session).json()
    client.put(url, headers=world.session, json=readme | {"body": "Web."})
    before = world.files(pid)
    late = world.push(FILES | {"duck.py": b"other"}, 1, pid)
    assert (late.status_code, late.json()["error"]["code"]) == (409, "OUT_OF_DATE")
    assert late.json()["error"]["details"] == {"version": 2}
    assert world.files(pid) == before
    # A new project where there is one already is the same mistake.
    again = world.push(FILES)
    assert again.json()["error"]["code"] == "OUT_OF_DATE"

    # And the web is held to it too.
    stale = client.put(url, headers=world.session, json=readme | {"body": "Late."})
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "OUT_OF_DATE")


def test_renames_and_deletions_are_told_apart(db, world):
    pid = _one(world)
    row = db.scalar(select(ProjectFile).where(ProjectFile.rel_path == "duck.3mf"))
    files = {
        "README.md": README,
        "robot.py": b"beak = 3\n",  # renamed and edited
        "out/robot.3mf": FILES["duck.3mf"],
    }
    renames = {"robot.py": "duck.py", "out/robot.3mf": "duck.3mf"}
    done = world.push(files, 1, pid, renames=renames).json()["changes"]
    assert done["removed"] == ["front.png"]
    assert done["added"] == []
    assert done["changed"] == ["robot.py"]
    assert {(r["from_path"], r["to_path"]) for r in done["renamed"]} == {
        ("duck.py", "robot.py"),
        ("duck.3mf", "out/robot.3mf"),
    }
    db.refresh(row)  # the same file, so what points at it still does
    assert (row.rel_path, row.is_output, row.active) == ("out/robot.3mf", True, True)
    # Two files swapping names is only content.
    assert sorted(world.files(pid)) == sorted(files)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"files": [{"path": "../x.py", "sha256": "0" * 64}]}, "INVALID_UPLOAD_PATH"),
        ({"files": [{"path": "a//x.py", "sha256": "0" * 64}]}, "INVALID"),
        ({"files": [{"path": "x.exe", "sha256": "0" * 64}]}, "EXTENSION_NOT_ALLOWED"),
        ({"files": [{"path": "x.zip", "sha256": "0" * 64}]}, "EXTENSION_NOT_ALLOWED"),
        ({"files": [{"path": "x.py", "sha256": "0" * 64}]}, "CONTENT_MISSING"),
        ({"files": [{"path": "x.py", "sha256": "0" * 64}] * 2}, "INVALID_PUSH"),
        ({"message": "  "}, "VALIDATION_ERROR"),
        ({"base": 3}, "INVALID_PUSH"),
        ({"path": "../up"}, "INVALID_PROJECT_PATH"),
        ({"path": "ducks/out"}, "INVALID_PROJECT_PATH"),
    ],
)
def test_a_bad_push_leaves_no_trace(db, world, change, code):
    refused = (
        world.push(FILES, **change)
        if "base" not in change
        else world.push(FILES, change["base"])
    )
    assert refused.status_code in {404, 409, 415, 422}, refused.text
    assert refused.json()["error"]["code"].startswith(code)
    assert db.scalar(select(func.count()).select_from(Project)) == 0


def test_bytes_are_checked_and_an_upload_goes_on(client, db, world):
    data = b"0123456789"
    body = {"sha256": sha(data), "size_bytes": 10}
    url = f"{world.base}/blobs"
    up = client.post(url, headers=world.token, json=body).json()
    client.put(
        f"/api/v1/uploads/{up['id']}/content",
        headers=world.token | {"Upload-Offset": "0"},
        content=data[:6],
    )
    again = client.post(url, headers=world.token, json=body).json()
    assert (again["id"], again["received_bytes"]) == (up["id"], 6)
    assert world.send(data)["status"] == "done"

    wrong = client.post(url, headers=world.token, json=body | {"sha256": "a" * 64})
    bad = client.put(
        f"/api/v1/uploads/{wrong.json()['id']}/content",
        headers=world.token | {"Upload-Offset": "0"},
        content=data,
    ).json()
    assert (bad["status"], bad["error_code"]) == ("failed", "UPLOAD_CORRUPTED")
    assert not storage.exists(
        storage.blob_key(uuid.UUID(world.catalog["id"]), "a" * 64)
    )
    empty = client.post(
        url, headers=world.token, json={"sha256": sha(b""), "size_bytes": 0}
    )
    assert empty.json()["status"] == "done"

    # What no push claimed goes after a week; what one did stays.
    pid = _one(world)
    db.execute(update(Upload).values(updated_at=utcnow()))
    assert pushing.drop_unclaimed(db) == 0
    later = utcnow() + dt.timedelta(days=8)
    assert pushing.drop_unclaimed(db, later) == 2
    key = storage.blob_key(uuid.UUID(world.catalog["id"]), sha(data))
    assert not storage.exists(key)
    assert all(
        storage.exists(storage.blob_key(uuid.UUID(world.catalog["id"]), h))
        for h in world.files(pid).values()
    )


def test_the_tree_is_what_a_clone_needs(client, world, make_user):
    pid = _one(world)
    tree = client.get(f"{world.base}/tree", headers=world.token).json()
    (p,) = tree["projects"]
    assert (tree["slug"], p["id"], p["path"], p["version"]) == (
        "taller",
        pid,
        "ducks/robot",
        1,
    )
    assert {f["path"]: f["sha256"] for f in p["files"]} == {
        k: sha(v) for k, v in FILES.items()
    }
    eve = auth(make_user("eve"))
    for method, url in (
        ("GET", f"{world.base}/tree"),
        ("GET", f"/api/v1/projects/{pid}/versions"),
        ("GET", f"/api/v1/projects/{pid}/versions/1"),
        ("GET", f"/api/v1/projects/{pid}/versions/1/content?path=duck.py"),
        ("POST", f"/api/v1/projects/{pid}/versions/1/restore"),
        ("POST", f"/api/v1/projects/{pid}/versions/1/archive/link"),
    ):
        assert client.request(method, url, headers=eve).status_code == 404, url


# --- reading and going back ---------------------------------------------------


def test_versions_are_read_compared_and_downloaded(client, world):
    pid = _one(world)
    world.push(
        FILES | {"duck.py": b"beak = 2\nprint(beak)\n", "duck.3mf": b"two"}, 1, pid
    )
    url = f"/api/v1/projects/{pid}/versions"
    get = lambda path: client.get(f"{url}{path}", headers=world.session)  # noqa: E731
    assert get("/1/content?path=duck.py").content == FILES["duck.py"]
    assert get("/2/content?path=duck.py").content.startswith(b"beak = 2")
    assert get("/1/content?path=nope.py").status_code == 404
    assert get("/9").json()["error"]["code"] == "VERSION_NOT_FOUND"

    files = {f["path"]: f for f in get("/1/compare?to=2").json()["files"]}
    assert set(files) == {"duck.py", "duck.3mf"}
    assert "-beak = 1\n+beak = 2\n" in files["duck.py"]["diff"]
    assert files["duck.3mf"]["reason"] == "binary"

    link = client.post(f"{url}/1/link?path=duck.3mf", headers=world.session).json()
    path = link["url"][link["url"].index("/versions/") :]
    assert client.get(f"/api/v1{path}").content == b"heavy one"
    link = client.post(f"{url}/1/archive/link", headers=world.session).json()
    path = link["url"][link["url"].index("/versions/") :]
    with zipfile.ZipFile(io.BytesIO(client.get(f"/api/v1{path}").content)) as z:
        assert z.read("ducks-robot-v1/duck.py") == FILES["duck.py"]
        assert len(z.namelist()) == 4

    said = client.patch(
        f"{url}/1", headers=world.session, json={"message": "First", "kept": True}
    ).json()
    assert (said["message"], said["kept"]) == ("First", True)


def test_going_back_makes_a_version(client, world):
    pid = _one(world)
    world.push({"README.md": b"# Other", "duck.py": b"x = 1\n"}, 1, pid)
    url = f"/api/v1/projects/{pid}/versions/1/restore"
    one = client.post(url, headers=world.session, json={"paths": ["duck.3mf"]}).json()
    assert (one["number"], one["restored_from"], one["event"]) == (3, 1, "restore_file")
    assert set(world.files(pid)) == {"README.md", "duck.py", "duck.3mf"}
    gone = client.post(url, headers=world.session, json={"paths": ["nope"]})
    assert gone.status_code == 404

    whole = client.post(url, headers=world.session).json()
    assert whole["number"] == 4
    assert world.files(pid) == {k: sha(v) for k, v in FILES.items()}
    detail = client.get(f"/api/v1/projects/{pid}", headers=world.session).json()
    assert detail["title"] == "Robot duck"
    # Already there: nothing to make.
    assert client.post(url, headers=world.session).json()["number"] == 4
    assert len(world.versions(pid)) == 4


# --- what keeps bytes alive ---------------------------------------------------


def test_nothing_deletes_what_a_version_needs(client, db, world):
    pid = _one(world)
    world.push({"README.md": README}, 1, pid)
    key = storage.blob_key(uuid.UUID(world.catalog["id"]), sha(FILES["duck.3mf"]))
    # It is in no project any more, and an expiry asks before deleting.
    assert referenced(db, key)
    assert not referenced(db, key, versions=False)
    assert not referenced(db, key + "0")


# --- purging ------------------------------------------------------------------


def _six(db, world) -> str:
    """Six versions, a day apart, with a heavy file each; two and three share."""
    pid = _one(world)
    for n in range(2, 7):
        heavy = b"heavy 2" if n in {2, 3} else f"heavy {n}".encode()
        script = f"n = {n}\n".encode()
        world.push(FILES | {"duck.3mf": heavy, "duck.py": script}, n - 1, pid)
    for v in db.scalars(select(ProjectVersion)):
        v.created_at = dt.datetime(2026, 1, v.number, 12, tzinfo=dt.UTC)
    db.commit()
    return pid


def test_a_purge_reports_and_then_frees_just_that(client, db, world):
    pid = _six(db, world)
    url = f"{world.base}/purge"
    versions = f"/api/v1/projects/{pid}/versions"
    client.patch(f"{versions}/4", headers=world.session, json={"kept": True})
    cid = uuid.UUID(world.catalog["id"])

    def there(data: bytes) -> bool:
        return storage.exists(storage.blob_key(cid, sha(data)))

    def ask(**body):
        return client.post(url, headers=world.session, json=body)

    assert ask().status_code == 422
    # Version 3 stays, and with it what version 2 shares with it.
    first = ask(before="2026-01-03").json()
    assert (first["done"], first["versions"]) == (False, 1)
    assert first["projects"][0]["versions"] == [1]
    assert first["freed_bytes"] == len(FILES["duck.3mf"])
    assert there(FILES["duck.3mf"])  # it only reported

    plan = ask(keep_last=1).json()
    assert plan["projects"][0]["versions"] == [1, 2, 3, 5]  # not 4, kept; not 6
    late = ask(keep_last=1, plan=first["plan"])
    assert (late.status_code, late.json()["error"]["code"]) == (409, "PURGE_CHANGED")
    client.patch(f"{versions}/5", headers=world.session, json={"kept": True})
    assert ask(keep_last=1, plan=plan["plan"]).status_code == 409
    assert there(FILES["duck.3mf"])

    plan = ask(keep_last=1).json()
    done = ask(keep_last=1, plan=plan["plan"]).json()
    assert (done["done"], done["freed_bytes"]) == (True, plan["freed_bytes"])
    assert [there(f"heavy {n}".encode()) for n in (2, 4, 5, 6)] == [
        False,
        True,
        True,
        True,
    ]
    assert not there(FILES["duck.3mf"])
    assert there(FILES["front.png"])  # every version has it, the current too

    rows = {v["number"]: v for v in world.versions(pid)}
    assert [n for n, v in rows.items() if v["purged_at"]] == [3, 2, 1]
    assert rows[1]["message"] == "Wider beak"
    listing = {
        f["path"]: f["purged"]
        for f in client.get(f"{versions}/1", headers=world.session).json()["listing"]
    }
    assert listing == {
        "README.md": False,
        "duck.py": False,
        "duck.3mf": True,
        "front.png": False,
    }
    # The script can still be read; the version not brought back whole.
    old = client.get(f"{versions}/1/content?path=duck.py", headers=world.session)
    assert old.content == FILES["duck.py"]
    refused = client.post(f"{versions}/1/restore", headers=world.session)
    assert refused.json()["error"]["code"] == "VERSION_PURGED"
    part = client.post(
        f"{versions}/1/restore", headers=world.session, json={"paths": ["duck.py"]}
    )
    assert part.status_code == 200
    diff = client.get(f"{versions}/1/compare?to=6", headers=world.session).json()
    assert {f["path"]: f["reason"] for f in diff["files"]} == {
        "duck.3mf": "binary",
        "duck.py": None,
    }

    everything = ask(keep_last=1, all_files=True).json()
    ask(keep_last=1, all_files=True, plan=everything["plan"])
    assert not there(b"n = 2\n")
    assert there(FILES["duck.py"])  # brought back, so it is the current one's
    log = db.scalars(select(AuditLog).where(AuditLog.action == "VERSIONS_PURGED"))
    assert len(log.all()) == 2


def test_only_an_owner_purges(client, db, world, make_user):
    _one(world)
    bea = make_user("bea")
    client.post(
        f"{world.base}/members",
        headers=world.session,
        json={"username": "bea", "role": "editor"},
    )
    r = client.post(f"{world.base}/purge", headers=auth(bea), json={"keep_last": 1})
    assert r.status_code == 403
    assert (
        db.scalar(select(func.count()).where(ProjectVersionFile.purged.is_(True))) == 0
    )


# --- tokens -------------------------------------------------------------------


def test_a_token_is_shown_once_and_can_be_revoked(client, db, world, make_user):
    listed = client.get("/api/v1/tokens", headers=world.session).json()
    (mine,) = listed
    whole = world.token["Authorization"].removeprefix("Bearer ")
    assert mine["name"] == "laptop"
    assert mine["prefix"] == whole[:8]
    assert whole not in str(listed)
    assert client.get("/api/v1/auth/me", headers=world.token).json()["username"] == (
        "ana"
    )
    assert client.get("/api/v1/tokens", headers=world.session).json()[0]["last_used_at"]

    url = f"/api/v1/tokens/{mine['id']}"
    assert client.delete(url, headers=auth(make_user("eve"))).status_code == 404
    assert client.delete(url, headers=world.session).status_code == 204
    gone = client.get("/api/v1/auth/me", headers=world.token)
    assert (gone.status_code, gone.json()["error"]["code"]) == (401, "INVALID_TOKEN")
    assert client.get("/api/v1/tokens", headers=world.session).json() == []


def test_a_deactivated_users_token_is_no_good(client, db, world):
    world.ana.active = False
    db.commit()
    r = client.get(f"{world.base}/tree", headers=world.token)
    assert r.status_code == 403


def test_what_no_token_may_do(client, world):
    some = uuid.uuid4()
    for method, url, body in (
        ("GET", "/tokens", None),
        ("POST", "/tokens", {"name": "another"}),
        ("DELETE", f"/tokens/{some}", None),
        ("PUT", "/auth/me/password", {"current_password": "a", "new_password": "b"}),
        ("GET", "/users", None),
        ("POST", f"/printers/{some}/bed-clear", None),
        ("POST", f"/printers/{some}/jobs", {"slice_id": str(some), "plate": 1}),
        ("POST", f"/print-jobs/{some}/pause", None),
        ("POST", f"/print-jobs/{some}/cancel", None),
        ("DELETE", f"/printers/{some}", None),
        ("DELETE", f"/catalogs/{world.catalog['id']}", None),
        (
            "POST",
            f"/catalogs/{world.catalog['id']}/members",
            {"username": "ana", "role": "owner"},
        ),
    ):
        r = client.request(method, f"/api/v1{url}", headers=world.token, json=body)
        assert (r.status_code, r.json()["error"]["code"]) == (
            403,
            "TOKEN_NOT_ALLOWED",
        ), url
