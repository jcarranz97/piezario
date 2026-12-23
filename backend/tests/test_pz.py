"""The real ``pz`` against a real server: every command, in a clean clone.

Skipped unless ``PZ_BIN`` names the program (CI builds it first). It has a
database and a file store of its own, since a server commits what it does.
"""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.conftest import BACKEND_DIR, TEST_DATABASE_URL

PZ = os.environ.get("PZ_BIN", "")
pytestmark = pytest.mark.skipif(not PZ, reason="PZ_BIN is not set")
README = "---\ntitle: Robot\ncover: front.png\n---\n\nA robot.\n"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory) -> Iterator[SimpleNamespace]:
    """A migrated, empty server on this machine."""
    root = tmp_path_factory.mktemp("server")
    url = make_url(TEST_DATABASE_URL).set(database="piezario_pz")
    admin = create_engine(TEST_DATABASE_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS piezario_pz WITH (FORCE)"))
        c.execute(text("CREATE DATABASE piezario_pz"))
    port = _free_port()
    env = os.environ | {
        "DATABASE_URL": url.render_as_string(hide_password=False),
        "MEDIA_ROOT": str(root / "files"),
        "WORK_DIR": str(root),
        "DEBUG": "true",
        "DEFAULT_ADMIN_PASSWORD": "secret-pass-1",
    }
    (root / "files").mkdir()
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=env,
        check=True,
        capture_output=True,
    )
    log = (root / "log").open("w")
    running = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
        cwd=BACKEND_DIR,
        env=env,
        stdout=log,
        stderr=log,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(f"{base}/api/v1/docs")
            break
        except httpx.TransportError:
            time.sleep(0.1)
    api = f"{base}/api/v1"
    signed = httpx.post(
        f"{api}/auth/login", data={"username": "admin", "password": "secret-pass-1"}
    )
    web = httpx.Client(
        base_url=api,
        headers={"Authorization": f"Bearer {signed.json()['access_token']}"},
        timeout=30,
    )
    yield SimpleNamespace(url=base, web=web, files=root / "files")
    running.terminate()
    running.wait(10)
    with admin.connect() as c:
        c.execute(text("DROP DATABASE piezario_pz WITH (FORCE)"))


@pytest.fixture
def world(server, tmp_path) -> SimpleNamespace:
    """A catalog with two projects, signed in to from a fresh home."""
    web = server.web
    slug = f"taller-{hashlib.sha256(str(tmp_path).encode()).hexdigest()[:8]}"
    catalog = web.post(
        "/catalogs", json={"slug": slug, "name": "Taller", "source_type": "hosted"}
    ).json()
    token = web.post("/tokens", json={"name": "test"}).json()["token"]
    home = tmp_path / "home"
    home.mkdir()
    clone = tmp_path / "clone"

    def run(*args: str, cwd: Path = clone, code: int = 0, **kw: Any) -> str:
        env = {"HOME": str(home), "PATH": os.environ["PATH"]} | kw.pop("env", {})
        done = subprocess.run(  # noqa: S603
            [PZ, *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            input=kw.pop("given", ""),
        )
        assert done.returncode == code, (args, done.stdout, done.stderr)
        return done.stdout + done.stderr if code else done.stdout

    def ask(*args: str, **kw: Any) -> dict[str, Any]:
        out = run("--json", *args, **kw)
        return json.loads(out.splitlines()[0])

    # The catalog is filled by pz itself, from a clone thrown away after.
    run("login", server.url, cwd=tmp_path, given=f"{token}\n")
    run("clone", slug, "seed", cwd=tmp_path)
    seed = tmp_path / "seed"
    write(seed, "ducks/robot/README.md", README)
    write(seed, "ducks/robot/robot.py", "beak = 1\nprint(beak)\n")
    write(seed, "ducks/robot/robot.3mf", "heavy " * 1000)
    write(seed, "ducks/robot/front.png", "png")
    write(seed, "tag/README.md", "# Tag\n")
    write(seed, "tag/tag.stl", "solid tag")
    run("new", "ducks/robot", cwd=seed)
    run("new", "tag", cwd=seed)
    run("push", "-m", "First", cwd=seed)
    shutil.rmtree(seed)

    def project(path: str) -> dict[str, Any]:
        found = web.get(
            f"/catalogs/{catalog['id']}/projects/by-path", params={"path": path}
        )
        return found.json()["project"]

    return SimpleNamespace(
        web=web,
        slug=slug,
        catalog=catalog["id"],
        token=token,
        home=home,
        clone=clone,
        tmp=tmp_path,
        run=run,
        ask=ask,
        project=project,
        url=server.url,
        files=server.files,
    )


def write(root: Path, rel: str, content: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def on_disk(root: Path) -> set[str]:
    return {
        str(p.relative_to(root))
        for p in root.rglob("*")
        if p.is_file() and ".piezario" not in p.parts and p.name != ".pzignore"
    }


ALL = {
    "ducks/robot/README.md",
    "ducks/robot/robot.py",
    "ducks/robot/robot.3mf",
    "ducks/robot/front.png",
    "tag/README.md",
    "tag/tag.stl",
}


def _clone(world, *args: str) -> dict[str, Any]:
    return world.ask("clone", world.slug, "clone", *args, cwd=world.tmp)


def test_signing_in(world):
    kept = world.home / ".config/piezario/tokens.json"
    assert kept.stat().st_mode & 0o777 == 0o600
    out = world.run("login", world.url, cwd=world.tmp, given="pz_wrong\n", code=4)
    assert "not good" in out
    world.run("login", world.url, cwd=world.tmp, given="hunter2\n", code=1)
    # A token that was revoked says so, and what to do.
    _clone(world)
    (one,) = [t for t in world.web.get("/tokens").json() if t["last_used_at"]][:1]
    world.web.delete(f"/tokens/{one['id']}")
    assert world.ask("status", code=4)["error"]["code"] == "INVALID_TOKEN"
    world.run("status", "--offline")
    world.run("logout", cwd=world.tmp)
    assert world.ask("status", code=4)["error"]["code"] == "SIGNED_OUT"


def test_a_clone_is_the_catalog_and_stays_clean(world):
    got = _clone(world)
    assert (got["projects"], got["files"]) == (2, 6)
    assert on_disk(world.clone) == ALL
    for path, sha in (
        (f["rel_path"], hashlib.sha256) for f in world.project("tag")["files"]
    ):
        served = world.web.get(
            f"/projects/{world.project('tag')['id']}/versions/1/content",
            params={"path": path},
        ).content
        local = (world.clone / "tag" / path).read_bytes()
        assert sha(served).digest() == sha(local).digest()
    clean = world.ask("status")
    assert (clean["projects"], clean["in_no_project"]) == ([], [])
    assert world.token not in (world.clone / ".piezario/state.json").read_text()
    again = world.run("clone", world.slug, "clone", cwd=world.tmp, code=1)
    assert "already" in again
    write(world.tmp, "full/x", "x")
    world.run("clone", world.slug, "full", cwd=world.tmp, code=1)
    world.run("clone", "nope", cwd=world.tmp, code=1)


def test_an_interrupted_clone_is_finished(world):
    _clone(world)
    state = world.clone / ".piezario/state.json"
    cut = json.loads(state.read_text()) | {"cloning": True}
    tag = next(i for i, p in cut["projects"].items() if p["path"] == "tag")
    del cut["projects"][tag]
    state.write_text(json.dumps(cut))
    (world.clone / "tag/tag.stl").unlink()
    assert "interrupted" in world.run("status", code=1)
    assert _clone(world)["files"] == 1  # only what was missing
    assert on_disk(world.clone) == ALL
    assert world.ask("status")["projects"] == []


def test_part_of_a_catalog(world):
    _clone(world, "--only", "ducks", "--no-binaries")
    assert on_disk(world.clone) == {"ducks/robot/README.md", "ducks/robot/robot.py"}
    assert world.ask("status")["projects"] == []  # nothing here was deleted
    # Pushing from there keeps what was never downloaded.
    write(world.clone, "ducks/robot/robot.py", "beak = 2\n")
    world.run("push", "-m", "Beak")
    files = {f["rel_path"] for f in world.project("ducks/robot")["files"]}
    assert files == {"README.md", "robot.py", "robot.3mf", "front.png"}
    listed = {p["path"]: p["here"] for p in world.ask("list")["projects"]}
    assert listed == {"ducks/robot": 2, "tag": None}
    world.run("get", "ducks/robot")
    world.run("get", "tag")
    assert on_disk(world.clone) == ALL
    assert world.ask("status")["projects"] == []


def test_every_change_is_told_and_pushed(world):
    _clone(world)
    robot = world.clone / "ducks/robot"
    write(robot, "robot.py", "beak = 2\nprint(beak)\n")
    write(robot, "notes.md", "new")
    write(robot, "robot.blend", "ignored")
    write(robot, "__pycache__/x.pyc", "ignored")
    (robot / "front.png").rename(robot / "face.png")
    world.run("mv", "robot.3mf", "out/plate.3mf", cwd=robot)
    write(robot, "out/plate.3mf", "heavy, and edited")
    (seen,) = world.ask("status")["projects"]
    changes = seen["changes"]
    assert (changes["added"], changes["changed"]) == (["notes.md"], ["robot.py"])
    assert changes["deleted"] == []
    assert [(r["from"], r["to"], r["edited"]) for r in changes["renamed"]] == [
        ("front.png", "face.png", False),
        ("robot.3mf", "out/plate.3mf", True),
    ]
    shown = world.run("diff", "ducks/robot/robot.py")
    assert "-beak = 1" in shown
    assert "+beak = 2" in shown

    dry = world.ask("push", "-m", "x", "--dry-run")
    assert dry["dry_run"]
    assert world.project("ducks/robot")["version"] == 1

    (sent,) = world.ask("push", "-m", "Wider beak")["projects"]
    # The face is the front, which the server has.
    assert (sent["version"], sent["files_sent"]) == (2, 3)
    p = world.project("ducks/robot")
    assert {f["rel_path"] for f in p["files"]} == {
        "README.md",
        "robot.py",
        "notes.md",
        "face.png",
        "out/plate.3mf",
    }
    (last, _first) = world.web.get(f"/projects/{p['id']}/versions").json()["items"]
    assert (last["message"], last["channel"], last["author"]) == (
        "Wider beak",
        "cli",
        "admin",
    )
    assert len(last["changes"]["renamed"]) == 2
    assert world.ask("push", "-m", "x")["projects"] == []
    assert "terminal" in world.run("log", "ducks/robot")


def test_only_some_files_are_pushed(world):
    _clone(world)
    robot = world.clone / "ducks/robot"
    write(robot, "robot.py", "beak = 2\n")
    write(robot, "draft.md", "not yet")
    write(robot, "README.md", README.replace("A robot.", "Changed."))
    world.run("mv", "robot.3mf", "plate.3mf", cwd=robot)
    write(robot, "plate.3mf", "edited")
    (robot / "front.png").unlink()
    write(world.clone, "tag/README.md", "# Other\n")

    def stored() -> set[str]:
        return {f["rel_path"] for f in world.project("ducks/robot")["files"]}

    (sent,) = world.ask("push", "robot.py", "-m", "Script", cwd=robot)["projects"]
    assert (sent["version"], sent["files_sent"]) == (2, 1)
    assert sent["changes"]["changed"] == ["robot.py"]
    assert stored() == {"README.md", "robot.py", "robot.3mf", "front.png"}
    assert "A robot." in world.project("ducks/robot")["body"]
    rows = {p["path"]: p["changes"] for p in world.ask("status")["projects"]}
    assert set(rows) == {"ducks/robot", "tag"}
    left = rows["ducks/robot"]
    assert (left["added"], left["changed"]) == (["draft.md"], ["README.md"])
    assert left["deleted"] == ["front.png"]
    assert left["renamed"][0]["edited"]  # still known, though edited

    # A deletion and a rename are chosen like anything else.
    world.run("push", "front.png", "-m", "No picture", cwd=robot)
    assert stored() == {"README.md", "robot.py", "robot.3mf"}
    world.run("push", "plate.3mf", "-m", "Plate", cwd=robot)
    assert stored() == {"README.md", "robot.py", "plate.3mf"}
    p = world.project("ducks/robot")
    page = world.web.get(f"/projects/{p['id']}/versions").json()
    assert page["items"][0]["changes"]["renamed"][0]["from_path"] == "robot.3mf"

    # A slip is told, and sends nothing.
    out = world.run("push", "robot.py", "draft.md", "-m", "x", cwd=robot, code=1)
    assert "has not changed" in out
    assert world.project("ducks/robot")["version"] == 4
    world.run("push", "--pick", "-m", "x", code=5)
    world.run("push", "-m", "The rest")
    assert world.ask("status")["projects"] == []
    assert stored() == {"README.md", "robot.py", "plate.3mf", "draft.md"}

    # Part of a new project: the rest is still to be sent.
    write(world.clone, "cats/cat.py", "cat")
    write(world.clone, "cats/later.md", "later")
    world.run("new", "cats")
    world.run("push", "cats/cat.py", "-m", "A cat")
    (cat,) = world.ask("status")["projects"]
    assert cat["changes"]["added"] == ["later.md"]


def test_files_are_picked_from_a_list(world):
    _clone(world)
    write(world.clone, "ducks/robot/robot.py", "beak = 2\n")
    write(world.clone, "ducks/robot/draft.md", "not yet")
    write(world.clone, "tag/README.md", "# Other\n")

    def answer(typed: str) -> tuple[int, str]:
        """As a person at a terminal would."""
        import pty

        ours, theirs = pty.openpty()
        os.write(ours, typed.encode())
        done = subprocess.run(  # noqa: S603
            [PZ, "push", "--pick", "-m", "Picked"],
            cwd=world.clone,
            env={"HOME": str(world.home), "PATH": os.environ["PATH"]},
            stdin=theirs,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        os.close(ours)
        os.close(theirs)
        return done.returncode, done.stdout + done.stderr

    code, shown = answer("q\n")
    assert code == 5
    assert "1  new       draft.md" in shown
    assert world.project("ducks/robot")["version"] == 1
    code, shown = answer("9\n2-3\n")
    assert (code, "from 1 to 3" in shown) == (0, True)
    assert world.project("tag")["version"] == 2
    names = {f["rel_path"] for f in world.project("ducks/robot")["files"]}
    assert "draft.md" not in names
    (left,) = world.ask("status")["projects"]
    assert left["changes"]["added"] == ["draft.md"]


def test_deleting(world):
    _clone(world)
    world.run("rm", "ducks/robot/front.png")
    world.run("rm", "ducks/robot", code=1)
    world.run("push", "-m", "No picture")
    names = {f["rel_path"] for f in world.project("ducks/robot")["files"]}
    assert "front.png" not in names

    for f in ("README.md", "robot.py"):
        (world.clone / "ducks/robot" / f).unlink()
    asked = world.ask("push", "-m", "Most", code=5)
    assert asked["error"]["code"] == "NEEDS_CONFIRMATION"
    assert world.project("ducks/robot")["version"] == 2
    world.run("--yes", "push", "-m", "Most")
    assert world.project("ducks/robot")["version"] == 3

    # A whole folder gone is not a deletion: it can be brought back.
    shutil.rmtree(world.clone / "tag")
    assert world.ask("status")["projects"][0]["folder_missing"]
    assert world.ask("push", "-m", "x")["projects"] == []
    world.run("get", "tag")
    assert (world.clone / "tag/tag.stl").read_text() == "solid tag"


def _edit_on_the_web(world, path: str, body: str) -> None:
    url = f"/projects/{world.project(path)['id']}/readme"
    readme = world.web.get(url).json()
    assert world.web.put(url, json=readme | {"body": body}).status_code == 200


def test_the_web_and_the_folder_change_at_once(world):
    _clone(world)
    _edit_on_the_web(world, "ducks/robot", "From the web.")
    assert world.ask("status")["projects"][0]["server_version"] == 2
    # Different files: the push is refused, the pull is quiet.
    write(world.clone, "ducks/robot/robot.py", "beak = 9\n")
    refused = world.ask("push", "-m", "x", code=3)
    assert refused["error"]["code"] == "OUT_OF_DATE"
    assert world.project("ducks/robot")["version"] == 2
    (pulled,) = world.ask("pull")["projects"]
    assert pulled["taken"] == ["README.md"]
    readme = world.clone / "ducks/robot/README.md"
    assert "From the web." in readme.read_text()
    assert (world.clone / "ducks/robot/robot.py").read_text() == "beak = 9\n"
    world.run("push", "-m", "Mine")
    assert world.project("ducks/robot")["version"] == 3

    # The same file: nothing is written until a side is chosen.
    for side, wins in (("--mine", "Here --mine."), ("--theirs", "There.")):
        _edit_on_the_web(world, "ducks/robot", "There.")
        readme.write_text(README.replace("A robot.", f"Here {side}."))
        stopped = world.ask("pull", code=3)
        assert stopped["error"]["code"] == "CONFLICT"
        (row,) = stopped["error"]["details"]["projects"]
        assert row["conflicts"] == ["ducks/robot/README.md"]
        assert f"Here {side}." in readme.read_text()
        assert "There." in world.run("diff", "--server", "ducks/robot/README.md")
        world.run("pull", side, "ducks/robot/README.md")
        assert wins in readme.read_text()
        world.run("push", "-m", "Settled")
        assert wins in world.project("ducks/robot")["body"]


def test_projects_come_go_and_move(world):
    _clone(world)
    other = world.tmp / "other"
    world.run("clone", world.slug, "other", cwd=world.tmp)

    write(world.clone, "cats/cat/cat.py", "cat = 1\n")
    assert world.ask("status")["in_no_project"] == ["cats/cat"]
    world.run("new", "cats/cat")
    world.run("new", "ducks", code=1)
    world.run("push", "cats", "-m", "A cat")
    moved = world.ask("mv", "ducks/robot", "birds/robot")
    assert moved["version"] == 2
    assert not (world.clone / "ducks").exists()
    assert world.ask("status")["projects"] == []
    world.web.delete(f"/projects/{world.project('tag')['id']}")

    write(other, "ducks/robot/robot.py", "kept = 1\n")
    rows = {r["path"]: r for r in world.ask("pull", cwd=other)["projects"]}
    assert rows["birds/robot"]["was"] == "ducks/robot"
    assert rows["cats/cat"]["new"]
    assert rows["tag"]["deleted_on_server"]
    assert (other / "birds/robot/robot.py").read_text() == "kept = 1\n"
    assert (other / "tag/tag.stl").exists()  # never deleted for one
    assert world.ask("status", cwd=other)["in_no_project"] == ["tag"]


def test_going_back(world):
    _clone(world)
    write(world.clone, "ducks/robot/robot.py", "beak = 2\n")
    refused = world.ask("restore", "ducks/robot", "v1", code=3)
    assert refused["error"]["code"] == "LOCAL_CHANGES"
    world.run("rm", "ducks/robot/robot.3mf")
    world.run("push", "-m", "Two")
    dry = world.ask("restore", "ducks/robot", "v1", "--dry-run")
    assert {f["path"] for f in dry["files"]} == {"robot.py", "robot.3mf"}
    one = world.ask("restore", "ducks/robot", "v1", "robot.3mf")
    assert one["version"] == 3
    script = world.clone / "ducks/robot/robot.py"
    assert (world.clone / "ducks/robot/robot.3mf").exists()
    assert script.read_text() == "beak = 2\n"
    whole = world.ask("restore", "ducks/robot", "v1")
    assert (whole["version"], whole["restored_from"]) == (4, 1)
    assert script.read_text().startswith("beak = 1")
    assert world.ask("restore", "ducks/robot", "v1")["created"] is False
    world.run("restore", "ducks/robot", "v9", code=1)
    assert world.ask("status")["projects"] == []


def test_undoing_what_was_not_pushed(world):
    _clone(world)
    robot = world.clone / "ducks/robot"

    def mess() -> None:
        write(robot, "robot.py", "beak = 2\n")
        write(robot, "new.md", "mine")
        write(robot, ".venv/lib/x.py", "a library")
        (robot / "front.png").rename(robot / "face.png")
        world.run("mv", "robot.3mf", "out/plate.3mf", cwd=robot)
        write(robot, "out/plate.3mf", "edited")
        write(world.clone, "tag/README.md", "# Other\n")

    mess()
    rows = {p["path"]: p["changes"] for p in world.ask("status")["projects"]}
    assert rows["ducks/robot"]["added"] == ["new.md"]
    before = on_disk(world.clone)
    dry = world.ask("revert", ".", "--dry-run")
    assert (dry["new_files_left"], len(dry["projects"])) == (1, 2)
    asked = world.ask("revert", ".", code=5)
    assert asked["error"]["code"] == "NEEDS_CONFIRMATION"
    assert on_disk(world.clone) == before
    assert (robot / "robot.py").read_text() == "beak = 2\n"

    # One file, from its own folder; the rest stays as it was.
    world.run("-y", "revert", "robot.py", cwd=robot)
    assert (robot / "robot.py").read_text().startswith("beak = 1")
    assert (world.clone / "tag/README.md").read_text() == "# Other\n"
    world.run("-y", "revert", "ducks/robot")
    assert (robot / "robot.3mf").read_text() == "heavy " * 1000
    assert not (robot / "out").exists()
    assert (robot / "front.png").read_text() == "png"
    rows = {p["path"]: p["changes"] for p in world.ask("status")["projects"]}
    assert rows["ducks/robot"]["added"] == ["new.md"]  # nobody said to delete it
    assert rows["ducks/robot"]["changed"] == []

    mess()
    (robot / "README.md").unlink()
    world.run("-y", "revert", ".", "--new")
    assert world.ask("status")["projects"] == []
    assert on_disk(world.clone) == ALL | {"ducks/robot/.venv/lib/x.py"}
    assert "Nothing to undo" in world.run("revert", ".")
    world.run("revert", code=2)

    write(world.clone, "cats/cat.py", "cat")
    world.run("new", "cats")
    world.run("revert", "cats")
    assert world.ask("status")["in_no_project"] == ["cats"]


def test_two_pushes_at_once_have_one_winner(world):
    clones = []
    for n in range(4):
        world.run("clone", world.slug, f"c{n}", cwd=world.tmp)
        clones.append(world.tmp / f"c{n}")
        write(clones[-1], "ducks/robot/robot.py", f"beak = {n} + 10\n")

    def push(at: Path) -> int:
        env = {"HOME": str(world.home), "PATH": os.environ["PATH"]}
        return subprocess.run(  # noqa: S603
            [PZ, "push", "-m", at.name],
            cwd=at,
            env=env,
            capture_output=True,
            check=False,
        ).returncode

    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(push, clones))
    assert codes == [0, 3, 3, 3]
    p = world.project("ducks/robot")
    assert p["version"] == 2
    page = world.web.get(f"/projects/{p['id']}/versions").json()
    assert page["total"] == 2


def test_purging(world):
    _clone(world)
    for n in (2, 3):
        write(world.clone, "ducks/robot/robot.3mf", f"heavy {n} " * 1000)
        world.run("push", "-m", f"v{n}")
    world.run("purge", code=1)
    dry = world.ask("purge", "--keep-last", "1", "--dry-run")
    assert (dry["done"], dry["versions"]) == (False, 2)

    def stored() -> int:
        return sum(p.stat().st_size for p in world.files.rglob("*") if p.is_file())

    before = stored()
    assert world.ask("purge", "--keep-last", "1", code=5)["error"]
    assert stored() == before
    done = world.ask("--yes", "purge", "--keep-last", "1")
    assert done["done"]
    assert before - stored() == dry["freed_bytes"] == done["freed_bytes"]
    assert "purged" in world.run("log", "ducks/robot")
    assert "purged" in world.run("log", "ducks/robot", "v1")
    gone = world.ask("restore", "ducks/robot", "v1", code=1)
    assert gone["error"]["code"] == "VERSION_PURGED"
    world.run("restore", "ducks/robot", "v1", "robot.py")


def test_what_the_server_refuses_is_said(world):
    _clone(world)
    write(world.clone, "tag/tool.exe", "x")
    out = world.ask("push", "-m", "x", code=1)
    assert out["error"]["code"] == "EXTENSION_NOT_ALLOWED"
    assert world.project("tag")["version"] == 1
    with (world.clone / ".pzignore").open("a") as f:
        f.write("*.exe\n")
    assert world.ask("push", "-m", "x")["projects"] == []
    away = world.run("status", cwd=world.tmp, code=1)
    assert "not in a clone" in away
    assert "pz push" in world.run("guide", cwd=world.tmp)
