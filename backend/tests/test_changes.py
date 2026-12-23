"""Changes, releases, pushing and purging (FR-326 to FR-342)."""

import datetime as dt
import hashlib
import io
import uuid
import zipfile
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, update

from app import storage
from app.audit_log.models import ActionChannel, AuditLog
from app.changes import copies, history, push as pushing
from app.changes.models import ProjectChange, ProjectChangeFile
from app.customizer import introspect, rundir
from app.inventory.models import CostSettings
from app.jobs.models import JobStatus
from app.models import utcnow
from app.projects.models import Project, ProjectFile
from app.slicing.models import SliceJob, SlicerStatus, SlicerVersion
from app.slicing.service import referenced
from app.uploads import service as uploads
from app.uploads.models import Upload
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

    def changes(project: str) -> list[dict]:
        page = client.get(f"/api/v1/projects/{project}/changes", headers=session)
        assert page.status_code == 200, page.text
        return page.json()["items"]

    def head(project: str) -> dict[str, str]:
        """The files of the latest change."""
        db.expire_all()
        p = db.get(Project, uuid.UUID(project))
        change = history.find(db, p.id, p.head)
        assert change is not None
        return {f.rel_path: f.content_hash for f in history.change_files(db, change.id)}

    def files(project: str) -> dict[str, str]:
        """The files everybody uses."""
        db.expire_all()
        return {
            f.rel_path: f.content_hash
            for f in history.current_files(db, uuid.UUID(project))
        }

    def release(*projects: str, **extra):
        return client.post(
            f"{base}/release",
            headers=session,
            json={"projects": [{"project_id": p} for p in projects]} | extra,
        )

    def show(path="ducks/robot", **params) -> dict:
        found = client.get(
            f"{base}/projects/by-path", headers=session, params={"path": path} | params
        )
        assert found.status_code == 200, found.text
        return found.json()["project"]

    return SimpleNamespace(
        ana=ana,
        session=session,
        token=token,
        base=base,
        catalog=catalog,
        send=send,
        push=push,
        changes=changes,
        files=files,
        head=head,
        release=release,
        show=show,
    )


def _one(world) -> str:
    made = world.push(FILES)
    assert made.status_code == 201, made.text
    return made.json()["project_id"]


# --- every change makes one ---------------------------------------------------


def test_every_way_of_changing_a_project_makes_one_change(client, db, world):
    made = client.post(
        f"{world.base}/projects", headers=world.session, json={"path": "tag"}
    ).json()
    pid, url = made["origin_id"], f"/api/v1/projects/{made['origin_id']}"
    assert (made["change"], made["head"], made["released_change"]) == (1, 1, None)
    assert made["id"] != pid

    readme = client.get(f"{url}/readme", headers=world.session).json()
    readme["body"] = "A tag."
    saved = client.put(f"{url}/readme", headers=world.session, json=readme).json()
    assert (saved["change"], saved["body"]) == (2, "A tag.")
    assert world.release(pid, notes="First").status_code == 201
    everybodys = world.files(pid)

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
    done = client.get(f"/api/v1/uploads/{up['id']}", headers=world.session).json()
    assert done["result"]["change"] == 3

    client.put(f"{url}/pricing", headers=world.session, json={"markup_percent": 50})
    shown = world.show("tag", change=4)
    (stl,) = [f for f in shown["files"] if f["name"] == "tag.stl"]
    gone = client.delete(f"/api/v1/files/{stl['id']}", headers=world.session)
    assert gone.json() == {"change": 5}

    # Not one of them reached what everybody uses.
    assert world.files(pid) == everybodys
    assert world.show("tag")["change"] == 2

    rows = world.changes(pid)
    assert [r["event"] for r in rows[::-1]] == [
        "create",
        "readme",
        "upload",
        "price",
        "delete",
    ]
    assert [r["number"] for r in rows] == [5, 4, 3, 2, 1]
    assert {(r["author"], r["channel"]) for r in rows} == {("ana", "web")}
    assert rows[2]["differences"]["added"] == ["tag.stl"]
    assert rows[0]["differences"]["removed"] == ["tag.stl"]
    assert [r["releases"] for r in rows] == [[], [], [], [1], []]

    # Moving is for everybody at once, and no change.
    moved = client.patch(url, headers=world.session, json={"path": "tags/tag"})
    assert moved.json()["path"] == "tags/tag"
    assert world.show("tags/tag", change=5)["path"] == "tags/tag"
    assert len(world.changes(pid)) == 5

    # Saving what is already there changes nothing.
    same = client.get(f"{url}/readme", headers=world.session).json()
    assert same["change"] == 5
    again = client.put(f"{url}/readme", headers=world.session, json=same).json()
    assert (again["change"], len(world.changes(pid))) == (5, 5)


def test_a_repositorys_projects_have_none(client, db, gh_catalog, repo):
    from tests.test_sync import do_sync, live

    do_sync(db, gh_catalog, repo)
    p = live(db, gh_catalog)["keychains/ysisi"]
    owner = db.get(Project, p.id)
    assert (owner.head, owner.released_change) == (None, None)
    assert db.scalar(select(func.count()).select_from(ProjectChange)) == 0


# --- pushing ------------------------------------------------------------------


def test_a_push_is_a_change_nobody_gets_until_released(client, db, world):
    pid = _one(world)
    # Told by what it says, but in no listing until somebody releases it.
    grid = client.get(f"{world.base}/projects", headers=world.session).json()
    assert (grid["items"], grid["unreleased_count"]) == ([], 1)
    asked = client.get(
        f"{world.base}/projects", headers=world.session, params={"unreleased": True}
    ).json()
    (card,) = asked["items"]
    assert (card["title"], card["unreleased"], card["id"]) == ("Robot duck", True, pid)
    assert card["has_readme"]
    assert client.get(
        f"/api/v1/files/{card['cover_file_id']}/content", headers=world.session
    ).content == (b"png")
    # Its page shows the latest there is.
    detail = world.show()
    assert (detail["change"], detail["released_change"]) == (1, None)
    cover = db.get(ProjectFile, uuid.UUID(detail["cover_file_id"]))
    assert cover.rel_path == "front.png"

    first = world.release(pid, notes="The first").json()["released"]
    assert first == [
        {"project_id": pid, "path": "ducks/robot", "release": 1, "change": 1}
    ]
    grid = client.get(f"{world.base}/projects", headers=world.session).json()
    assert ([p["id"] for p in grid["items"]], grid["unreleased_count"]) == ([pid], 0)
    assert world.show()["id"] == pid

    script = b"beak = 2\nprint(beak)\n"
    changed = FILES | {"duck.py": script}
    lacking = client.post(
        f"{world.base}/blobs/missing",
        headers=world.token,
        json={"hashes": [sha(d) for d in changed.values()]},
    ).json()
    assert lacking == {"missing": [sha(script)]}  # and nothing else is sent
    second = world.push(changed, 1, pid)
    assert (second.status_code, second.json()["change"]) == (201, 2)
    assert second.json()["differences"]["changed"] == ["duck.py"]
    assert world.files(pid)["duck.py"] == sha(FILES["duck.py"])
    assert world.head(pid)["duck.py"] == sha(script)
    (latest, first) = world.changes(pid)
    assert (latest["message"], latest["channel"]) == ("Wider beak", "cli")
    assert sorted(first["differences"]["added"]) == sorted(FILES)

    same = world.push(changed, 2, pid)
    assert (same.status_code, same.json()["created"]) == (200, False)
    assert same.json()["change"] == 2
    # Pushed and released at once, though there is nothing new to push.
    both = world.push(changed, 2, pid, release=True).json()
    assert (both["created"], both["release"]) == (False, 2)
    assert world.files(pid)["duck.py"] == sha(script)
    log = db.scalars(select(AuditLog).where(AuditLog.action == "PROJECT_PUSHED")).all()
    assert [x.channel.value for x in log] == ["cli", "cli"]


def test_a_push_from_an_old_change_changes_nothing(client, world):
    pid = _one(world)
    url = f"/api/v1/projects/{pid}/readme"
    readme = client.get(url, headers=world.session).json()
    client.put(url, headers=world.session, json=readme | {"body": "Web."})
    before = world.head(pid)
    late = world.push(FILES | {"duck.py": b"other"}, 1, pid)
    assert (late.status_code, late.json()["error"]["code"]) == (409, "OUT_OF_DATE")
    assert late.json()["error"]["details"] == {"change": 2}
    assert world.head(pid) == before
    # A new project where there is one already is the same mistake.
    again = world.push(FILES)
    assert again.json()["error"]["code"] == "OUT_OF_DATE"

    # And the web is held to it too.
    stale = client.put(url, headers=world.session, json=readme | {"body": "Late."})
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "OUT_OF_DATE")


# --- releases -------------------------------------------------------------------


def test_releasing(client, db, world):
    pid = _one(world)
    world.release(pid)
    world.push(FILES | {"duck.py": b"two"}, 1, pid)
    world.push(FILES | {"duck.py": b"three"}, 2, pid)
    url = f"/api/v1/projects/{pid}"
    seen = client.get(f"{url}/release-preview", headers=world.session).json()
    assert (seen["release"], [c["number"] for c in seen["changes"]]) == (2, [3, 2])
    assert world.release(pid, notes="  New beak ").status_code == 201
    assert world.files(pid)["duck.py"] == sha(b"three")
    again = world.release(pid)
    assert again.json()["error"]["code"] == "ALREADY_RELEASED"

    # A bad one is taken back by releasing the one before.
    back = client.post(
        f"{world.base}/release",
        headers=world.token,
        json={"projects": [{"project_id": pid, "change": 1}], "notes": "Back"},
    ).json()["released"]
    assert (back[0]["release"], back[0]["change"]) == (3, 1)
    assert world.files(pid)["duck.py"] == sha(FILES["duck.py"])
    assert world.head(pid)["duck.py"] == sha(b"three")
    rows = client.get(f"{url}/releases", headers=world.session).json()
    assert [(r["number"], r["change"], r["notes"], r["channel"]) for r in rows] == [
        (3, 1, "Back", "cli"),
        (2, 3, "New beak", "web"),
        (1, 1, "", "web"),
    ]
    assert world.changes(pid)[-1]["releases"] == [3, 1]
    assert world.show(release=2)["change"] == 3
    missing = client.get(
        f"{world.base}/projects/by-path",
        headers=world.session,
        params={"path": "ducks/robot", "change": 9},
    )
    assert missing.status_code == 404


def test_several_projects_are_released_together_or_not_at_all(client, world):
    one = _one(world)
    two = world.push({"a.py": b"a"}, path="ducks/other").json()["project_id"]
    world.release(two)
    refused = world.release(one, two)  # the second has nothing new
    assert refused.json()["error"]["code"] == "ALREADY_RELEASED"
    assert world.show()["released_change"] is None
    world.push({"a.py": b"b"}, 1, two)
    assert world.release(one, two).status_code == 201
    assert (world.files(one), world.files(two)) == (
        {k: sha(v) for k, v in FILES.items()},
        {"a.py": sha(b"b")},
    )


# --- working copies ---------------------------------------------------------------


def test_a_change_is_used_in_full_and_shows_nowhere(client, db, world, file_store):
    pid = _one(world)
    world.release(pid)
    kit = {"README.md": b"---\ncomponents: [ducks/robot]\nsupplies: [ring]\n---\n"}
    world.push(kit, path="kits/one", release=True)
    stored = sorted(p.name for p in file_store.rglob("*") if p.is_file())
    tried = FILES | {
        "README.md": README.replace(b"Robot duck", b"Tried"),
        "duck.stl": b"solid",
    }
    world.push(tried, 1, pid)
    before = db.scalar(select(func.count()).select_from(Project))
    shown = world.show(change=2)
    assert (shown["title"], shown["origin_id"], shown["change"]) == ("Tried", pid, 2)
    assert shown["editable"]
    assert world.show(change=2)["id"] == shown["id"]  # the same one again
    assert db.scalar(select(func.count()).select_from(Project)) == before + 1
    # It is a project to everything that takes one...
    for path in ("", "/cost", "/readme", "/changes", "/prints"):
        got = client.get(f"/api/v1/projects/{shown['id']}{path}", headers=world.session)
        assert got.status_code in {200, 204}, path
    # ...and to nothing that looks for them.
    catalog = world.catalog["id"]
    for url in (
        f"{world.base}/projects",
        f"{world.base}/projects?archived=true&unreleased=true",
        f"{world.base}/projects?search=tried&unreleased=true",
        f"{world.base}/lab/files",
        f"{world.base}/tree",
        f"{world.base}/tree?latest=true",
        f"{world.base}/supplies/ring/uses",
        f"{world.base}/pricing-differences",
    ):
        got = client.get(url, headers=world.session)
        assert shown["id"] not in got.text, url
    facets = client.get(f"{world.base}/projects", headers=world.session).json()
    assert facets["total"] == 2
    counted = client.get(f"/api/v1/catalogs/{catalog}", headers=world.session).json()
    assert (counted["project_count"], counted["file_count"]) == (2, 5)
    # It takes no room: only what was pushed is new.
    now = sorted(p.name for p in file_store.rglob("*") if p.is_file())
    new = {sha(tried["README.md"]), sha(b"solid")}
    assert set(now) - set(stored) == new

    # An older one is only to be read.
    world.push(tried | {"duck.stl": b"solid 2"}, 2, pid)
    old = world.show(change=2)
    assert not old["editable"]
    late = client.put(
        f"/api/v1/projects/{old['id']}/pricing",
        headers=world.session,
        json={"markup_percent": 10},
    )
    assert late.json()["error"]["code"] == "OUT_OF_DATE"

    # What is the project's is one, whichever change is looked at.
    put = client.put(
        f"/api/v1/projects/{old['id']}/archived",
        headers=world.session,
        json={"archived": True},
    )
    assert put.json()["archived"]
    assert world.show()["archived"]
    client.post(
        f"/api/v1/projects/{old['id']}/listings",
        headers=world.session,
        json={"url": "https://www.etsy.com/listing/1"},
    )
    assert len(world.show()["listings"]) == 1


def test_copies_go_when_nobody_uses_them(client, db, world):
    pid = _one(world)
    world.release(pid)
    world.push(FILES | {"duck.py": b"two"}, 1, pid)
    world.show(change=2)
    assert copies.drop_unused(db) == 0
    later = utcnow() + dt.timedelta(days=31)
    copies.drop_unused(db, later)
    left = select(func.count()).where(Project.copy_of.is_not(None))
    assert db.scalar(left) == 0
    assert world.show(change=2)["change"] == 2  # and come back when asked


def test_what_was_tried_together_is_generated_together(client, db, world):
    generator = {"gen.py": b'HERE.parent / "model" / "part.3mf"'}
    gen = world.push(generator, path="pencil/gen", release=True).json()["project_id"]
    model = world.push({"part.3mf": b"old"}, path="pencil/model", release=True)
    model = model.json()["project_id"]
    world.push({"part.3mf": b"new"}, 1, model)
    world.push({"gen.py": generator["gen.py"] + b"  # 2"}, 1, gen)

    def reads(project: str) -> set[str]:
        row = db.get(Project, uuid.UUID(project))
        return {p.content_hash for p in rundir.resolve_inputs(db, row)[0]}

    assert reads(gen) == {sha(b"old")}
    tried = world.show("pencil/gen", change=2)
    assert reads(tried["id"]) == {sha(b"new")}
    # Whoever releases one is told of the other.
    seen = client.get(
        f"/api/v1/projects/{gen}/release-preview", headers=world.session
    ).json()
    assert [n["path"] for n in seen["unreleased_neighbours"]] == ["pencil/model"]
    world.release(gen, model)
    assert reads(gen) == {sha(b"new")}


def test_each_file_says_which_change_last_altered_it(client, world):
    pid = _one(world)
    world.release(pid)
    other = {k: v for k, v in FILES.items() if k != "duck.3mf"}
    world.push(FILES | {"duck.py": b"two"}, 1, pid)
    world.push(other | {"duck.py": b"two", "new.md": b"n"}, 2, pid)
    world.push(FILES | {"duck.py": b"two", "new.md": b"n"}, 3, pid)

    def at(**params) -> dict[str, int]:
        return {f["rel_path"]: f["change"] for f in world.show(**params)["files"]}

    assert set(at().values()) == {1}  # what is released
    assert at(change=2) == at() | {"duck.py": 2}
    # Gone in #3 and back in #4, though with the same bytes.
    assert at(change=4) == at() | {"duck.py": 2, "new.md": 3, "duck.3mf": 4}


def test_the_form_of_what_is_being_tried_is_read_first(db, world, monkeypatch):
    monkeypatch.setattr(introspect.settings, "CUSTOMIZER_RUNNER", "local")
    readme = b"---\ncustomize:\n  script: gen.py\n---\n"
    files = {"README.md": readme, "gen.py": b"import helper"}
    gen = world.push(files, path="z/gen", release=True).json()["project_id"]
    for name in "abc":
        other = {"README.md": readme, "gen.py": name.encode()}
        world.push(other, path=f"z/{name}", release=True)
    world.push(files | {"gen.py": b"import helper  # 2"}, 1, gen)
    tried = uuid.UUID(world.show("z/gen", change=2)["id"])
    db.expire_all()
    assert introspect.pending(db)[0].id == tried

    # In whatever order the neighbours come, the form is the same.
    row = db.get(Project, tried)
    before = introspect.revision(db, row)
    found, missing = rundir.resolve_inputs(db, row)
    assert len(found) > 1
    monkeypatch.setattr(
        rundir, "resolve_inputs", lambda _db, _p: (found[::-1], missing)
    )
    assert introspect.revision(db, row) == before


def test_what_was_made_while_testing_comes_along(client, db, world):
    pid = _one(world)
    world.release(pid)
    world.push(FILES | {"duck.3mf": b"two"}, 1, pid)
    world.push(FILES | {"duck.3mf": b"three"}, 2, pid)
    version = SlicerVersion(
        family="bambu-studio", version="1", status=SlicerStatus.ACTIVE
    )
    cid = uuid.UUID(world.catalog["id"])
    db.add_all([version, CostSettings(catalog_id=cid, filament_per_kg=Decimal(20))])
    db.flush()

    def slice_of(change: int, grams: float) -> SliceJob:
        shown = world.show(change=change)
        (f,) = [f for f in shown["files"] if f["name"] == "duck.3mf"]
        job = SliceJob(
            catalog_id=uuid.UUID(world.catalog["id"]),
            project_id=uuid.UUID(shown["id"]),
            project_file_id=uuid.UUID(f["id"]),
            input_name="duck.3mf",
            family="bambu-studio",
            slicer_version_id=version.id,
            presets={"process": {"ref": "x", "name": "0.20mm"}},
            channel=ActionChannel.WEB,
            cache_key=uuid.uuid4().hex,
            status=JobStatus.DONE,
            summary={"sliced": True, "plates": 1, "grams": grams, "seconds": 60},
        )
        db.add(job)
        db.commit()
        return job

    def priced(project: str) -> str | None:
        r = client.get(f"/api/v1/projects/{project}/cost", headers=world.session)
        found = r.json() if r.status_code == 200 else None
        return found["unsaved"]["slice_id"] if found and found["unsaved"] else None

    made = slice_of(2, 10)
    later = slice_of(3, 500)
    assert priced(pid) is None  # nobody else's price moves with a test
    assert priced(world.show(change=2)["id"]) == str(made.id)
    world.release(pid, projects=[{"project_id": pid, "change": 2}])

    assert priced(pid) == str(made.id)
    (f,) = [f for f in world.show()["files"] if f["name"] == "duck.3mf"]
    seen = client.get(
        "/api/v1/lab/slices",
        headers=world.session,
        params={"kind": "project", "file_id": f["id"]},
    ).json()
    assert [s["id"] for s in seen] == [str(made.id)]
    assert str(later.id) not in str(seen)
    # Nor is a copy something was made from ever dropped.
    copies.drop_unused(db, utcnow() + dt.timedelta(days=400))
    assert db.get(Project, made.project_id) is not None


def test_renames_and_deletions_are_told_apart(db, world):
    pid = _one(world)
    world.release(pid)
    row = db.scalar(
        select(ProjectFile).where(
            ProjectFile.rel_path == "duck.3mf",
            ProjectFile.project_id == uuid.UUID(pid),
        )
    )
    files = {
        "README.md": README,
        "robot.py": b"beak = 3\n",  # renamed and edited
        "out/robot.3mf": FILES["duck.3mf"],
    }
    renames = {"robot.py": "duck.py", "out/robot.3mf": "duck.3mf"}
    done = world.push(files, 1, pid, renames=renames).json()["differences"]
    assert done["removed"] == ["front.png"]
    assert done["added"] == []
    assert done["changed"] == ["robot.py"]
    assert {(r["from_path"], r["to_path"]) for r in done["renamed"]} == {
        ("duck.py", "robot.py"),
        ("duck.3mf", "out/robot.3mf"),
    }
    world.release(pid)
    db.refresh(row)  # the same file, so what points at it still does
    assert (row.rel_path, row.is_output, row.active) == ("out/robot.3mf", True, True)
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
        for h in world.head(pid).values()
    )


def test_the_tree_is_what_a_clone_needs(client, world, make_user):
    pid = _one(world)

    def tree(**params) -> dict:
        got = client.get(f"{world.base}/tree", headers=world.token, params=params)
        (p,) = got.json()["projects"]
        return p

    assert (tree()["change"], tree()["files"]) == (0, [])  # nothing for everybody
    assert tree(latest=True)["change"] == 1
    world.release(pid)
    world.push(FILES | {"duck.py": b"two"}, 1, pid)
    p = tree()
    assert (p["id"], p["path"]) == (pid, "ducks/robot")
    assert (p["change"], p["head"], p["released_change"], p["release"]) == (1, 2, 1, 1)
    assert {f["path"]: f["sha256"] for f in p["files"]} == {
        k: sha(v) for k, v in FILES.items()
    }
    p = tree(latest=True)
    assert p["change"] == 2
    assert sha(b"two") in {f["sha256"] for f in p["files"]}
    eve = auth(make_user("eve"))
    for method, url in (
        ("GET", f"{world.base}/tree"),
        ("GET", f"/api/v1/projects/{pid}/changes"),
        ("GET", f"/api/v1/projects/{pid}/changes/1"),
        ("GET", f"/api/v1/projects/{pid}/changes/1/content?path=duck.py"),
        ("POST", f"/api/v1/projects/{pid}/changes/1/restore"),
        ("POST", f"/api/v1/projects/{pid}/changes/1/archive/link"),
        ("POST", f"/api/v1/projects/{pid}/changes/1/open"),
        ("GET", f"/api/v1/projects/{pid}/releases"),
        ("GET", f"/api/v1/projects/{pid}/release-preview"),
        ("GET", f"/api/v1/projects/{world.show(change=2)['id']}"),
    ):
        assert client.request(method, url, headers=eve).status_code == 404, url


# --- reading and going back ---------------------------------------------------


def test_changes_are_read_compared_and_downloaded(client, world):
    pid = _one(world)
    world.push(
        FILES | {"duck.py": b"beak = 2\nprint(beak)\n", "duck.3mf": b"two"}, 1, pid
    )
    url = f"/api/v1/projects/{pid}/changes"
    get = lambda path: client.get(f"{url}{path}", headers=world.session)  # noqa: E731
    assert get("/1/content?path=duck.py").content == FILES["duck.py"]
    assert get("/2/content?path=duck.py").content.startswith(b"beak = 2")
    assert get("/1/content?path=nope.py").status_code == 404
    assert get("/9").json()["error"]["code"] == "CHANGE_NOT_FOUND"

    files = {f["path"]: f for f in get("/1/compare?to=2").json()["files"]}
    assert set(files) == {"duck.py", "duck.3mf"}
    assert "-beak = 1\n+beak = 2\n" in files["duck.py"]["diff"]
    assert files["duck.3mf"]["reason"] == "binary"

    link = client.post(f"{url}/1/link?path=duck.3mf", headers=world.session).json()
    path = link["url"][link["url"].index("/changes/") :]
    assert client.get(f"/api/v1{path}").content == b"heavy one"
    link = client.post(f"{url}/1/archive/link", headers=world.session).json()
    path = link["url"][link["url"].index("/changes/") :]
    with zipfile.ZipFile(io.BytesIO(client.get(f"/api/v1{path}").content)) as z:
        assert z.read("ducks-robot-1/duck.py") == FILES["duck.py"]
        assert len(z.namelist()) == 4

    said = client.patch(
        f"{url}/1", headers=world.session, json={"message": "First", "kept": True}
    ).json()
    assert (said["message"], said["kept"]) == ("First", True)


def test_going_back_makes_a_change(client, world):
    pid = _one(world)
    world.push({"README.md": b"# Other", "duck.py": b"x = 1\n"}, 1, pid)
    url = f"/api/v1/projects/{pid}/changes/1/restore"
    one = client.post(url, headers=world.session, json={"paths": ["duck.3mf"]}).json()
    assert (one["number"], one["restored_from"], one["event"]) == (3, 1, "restore_file")
    assert set(world.head(pid)) == {"README.md", "duck.py", "duck.3mf"}
    gone = client.post(url, headers=world.session, json={"paths": ["nope"]})
    assert gone.status_code == 404

    whole = client.post(url, headers=world.session).json()
    assert whole["number"] == 4
    assert world.head(pid) == {k: sha(v) for k, v in FILES.items()}
    assert world.show()["title"] == "Robot duck"
    # Already there: nothing to make.
    assert client.post(url, headers=world.session).json()["number"] == 4
    assert len(world.changes(pid)) == 4


# --- what keeps bytes alive ---------------------------------------------------


def test_nothing_deletes_what_a_change_needs(client, db, world):
    pid = _one(world)
    world.push({"README.md": README}, 1, pid)
    key = storage.blob_key(uuid.UUID(world.catalog["id"]), sha(FILES["duck.3mf"]))
    world.release(pid)
    # It is in no project any more, and an expiry asks before deleting.
    assert referenced(db, key)
    assert not referenced(db, key, changes=False)
    assert not referenced(db, key + "0")


# --- purging ------------------------------------------------------------------


def _six(db, world) -> str:
    """Six changes, a day apart, with a heavy file each; two and three share."""
    pid = _one(world)
    for n in range(2, 7):
        heavy = b"heavy 2" if n in {2, 3} else f"heavy {n}".encode()
        script = f"n = {n}\n".encode()
        world.push(FILES | {"duck.3mf": heavy, "duck.py": script}, n - 1, pid)
    for v in db.scalars(select(ProjectChange)):
        v.created_at = dt.datetime(2026, 1, v.number, 12, tzinfo=dt.UTC)
    db.commit()
    return pid


def test_a_purge_reports_and_then_frees_just_that(client, db, world):
    pid = _six(db, world)
    url = f"{world.base}/purge"
    changes = f"/api/v1/projects/{pid}/changes"
    client.patch(f"{changes}/4", headers=world.session, json={"kept": True})
    cid = uuid.UUID(world.catalog["id"])

    def there(data: bytes) -> bool:
        return storage.exists(storage.blob_key(cid, sha(data)))

    def ask(**body):
        return client.post(url, headers=world.session, json=body)

    assert ask().status_code == 422
    # Change 3 stays, and with it what change 2 shares with it.
    first = ask(before="2026-01-03").json()
    assert (first["done"], first["changes"]) == (False, 1)
    assert first["projects"][0]["changes"] == [1]
    assert first["freed_bytes"] == len(FILES["duck.3mf"])
    assert there(FILES["duck.3mf"])  # it only reported

    plan = ask(keep_last=1).json()
    assert plan["projects"][0]["changes"] == [
        1,
        2,
        3,
        5,
    ]  # not 4, kept; not 6, the latest
    late = ask(keep_last=1, plan=first["plan"])
    assert (late.status_code, late.json()["error"]["code"]) == (409, "PURGE_CHANGED")
    client.patch(f"{changes}/5", headers=world.session, json={"kept": True})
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
    assert there(FILES["front.png"])  # every change has it, the current too

    rows = {v["number"]: v for v in world.changes(pid)}
    assert [n for n, v in rows.items() if v["purged_at"]] == [3, 2, 1]
    assert rows[1]["message"] == "Wider beak"
    listing = {
        f["path"]: f["purged"]
        for f in client.get(f"{changes}/1", headers=world.session).json()["listing"]
    }
    assert listing == {
        "README.md": False,
        "duck.py": False,
        "duck.3mf": True,
        "front.png": False,
    }
    # The script can still be read; the change not brought back whole.
    old = client.get(f"{changes}/1/content?path=duck.py", headers=world.session)
    assert old.content == FILES["duck.py"]
    refused = client.post(f"{changes}/1/restore", headers=world.session)
    assert refused.json()["error"]["code"] == "CHANGE_PURGED"
    part = client.post(
        f"{changes}/1/restore", headers=world.session, json={"paths": ["duck.py"]}
    )
    assert part.status_code == 200
    diff = client.get(f"{changes}/1/compare?to=6", headers=world.session).json()
    assert {f["path"]: f["reason"] for f in diff["files"]} == {
        "duck.3mf": "binary",
        "duck.py": None,
    }

    everything = ask(keep_last=1, all_files=True).json()
    ask(keep_last=1, all_files=True, plan=everything["plan"])
    assert not there(b"n = 2\n")
    assert there(FILES["duck.py"])  # brought back, so it is the current one's
    log = db.scalars(select(AuditLog).where(AuditLog.action == "CHANGES_PURGED"))
    assert len(log.all()) == 2


def test_a_released_change_is_never_purged(client, db, world):
    pid = _six(db, world)
    for n in (2, 3):
        world.release(pid, projects=[{"project_id": pid, "change": n}])
    world.show(change=1)  # somebody is looking at one that goes

    def ask(**body):
        return client.post(
            f"{world.base}/purge", headers=world.session, json={"keep_last": 1} | body
        ).json()

    plan = ask()
    assert plan["projects"][0]["changes"] == [1, 4, 5]
    assert ask(plan=plan["plan"])["done"]
    cid = uuid.UUID(world.catalog["id"])
    assert storage.exists(storage.blob_key(cid, sha(b"heavy 2")))
    assert not storage.exists(storage.blob_key(cid, sha(b"heavy 4")))
    assert not storage.exists(storage.blob_key(cid, sha(FILES["duck.3mf"])))
    names = {f["name"] for f in world.show(change=1)["files"]}
    assert names == {"README.md", "duck.py", "front.png"}
    refused = world.release(pid, projects=[{"project_id": pid, "change": 1}])
    assert refused.json()["error"]["code"] == "CHANGE_PURGED"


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
        db.scalar(select(func.count()).where(ProjectChangeFile.purged.is_(True))) == 0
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
