"""Slicer versions, presets and slices (FR-299 to FR-308, FR-318, FR-319).

A real slicer is hundreds of megabytes, so these tests install a fake
one: a profiles tree shaped like the real ones and an ``AppRun`` that
records the presets it was handed and writes a ``.gcode.3mf`` the way
the real one does. The process runner runs it like any slicer.
"""

import dataclasses
import datetime as dt
import io
import json
import shutil
import tracemalloc
import uuid
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app import storage
from app.catalogs.models import CatalogMember
from app.inventory.models import CostSettings, Filament
from app.jobs import service as jobs, worker
from app.jobs.models import Job, JobStatus
from app.models import utcnow
from app.projects.models import Project, ProjectFile
from app.slices import plates as slice_plates
from app.slicing import inspect3mf, installer, onbed, prepare, presets, service
from app.slicing.families import FAMILIES
from app.slicing.models import SliceJob, SliceJobFile, SlicerStatus, SlicerVersion
from app.users.models import User
from tests.conftest import auth, write
from tests.test_sync import do_sync, live

FAMILY = FAMILIES["snapmaker-orca"]

FAKE_APPRUN = r'''#!/usr/bin/env python3
"""Records its arguments and presets, writes what the real CLI writes."""
import json, sys, zipfile
args = sys.argv[1:]
settings = args[args.index("--load-settings") + 1].split(";")
filaments = args[args.index("--load-filaments") + 1].split(";")
out = args[args.index("--export-3mf") + 1]
seen = {n: json.load(open(n)) for n in settings + filaments}
fil = seen[filaments[0]]
if fil.get("name") == "Crash":
    sys.exit(139)
process = seen["process.json"]
if process.get("tower_fits") not in (None, process.get("wipe_tower_x")):
    said = "Found G-code outside of the printable area."
    json.dump({"return_code": -100, "error_string": said}, open("result.json", "w"))
    sys.exit(156)
if process.get("brim_width") == "99":
    print("run found error, return -18, exit...")
    print("Param values in 3mf/config error: ")
    print("brim_width: too wide 99")
    json.dump({"return_code": -18}, open("result.json", "w"))
    sys.exit(238)
own = {"brim_type": "auto_brim", "brim_width": "5", "seam_position": "aligned"}
own |= {"outer_wall_speed": ["200", "500"], "support_type": "normal(auto)"}
info = (
    '<config><plate><metadata key="index" value="1"/>'
    '<metadata key="prediction" value="469"/><metadata key="weight" value="2.08"/>'
    '<filament id="1" type="PLA" color="#FF8899" used_m="0.7" used_g="2.08"/>'
    "</plate></config>"
)
with zipfile.ZipFile(out, "w") as z:
    z.writestr("Metadata/slice_info.config", info)
    z.writestr("Metadata/plate_1.gcode", "; HEADER\nG1 X1 Y1 E1\n")
    src = zipfile.ZipFile(args[-1]) if args[-1].endswith(".3mf") else None
    project = (
        json.loads(src.read("Metadata/project_settings.config"))
        if src and "Metadata/project_settings.config" in src.namelist()
        else None
    )
    used = own | process
    if used["seam_position"] == "random":
        used["seam_position"] = "aligned"  # as they do with what they do not know
    z.writestr("Metadata/project_settings.config", json.dumps(used))
    z.writestr(
        "Metadata/piezario-seen.json",
        json.dumps({"args": args, "seen": seen, "project": project}),
    )
json.dump({"return_code": 0, "error_string": "Success."}, open("result.json", "w"))
'''


def _json(root: Path, rel: str, data: dict) -> None:
    path = root / presets.PROFILES / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def fake_slicer(root: Path) -> Path:
    """A slicer folder: an AppRun and a small vendor profile tree."""
    root.mkdir(parents=True, exist_ok=True)
    app = root / "AppRun"
    app.write_text(FAKE_APPRUN)
    app.chmod(0o755)
    _json(
        root,
        "Snapmaker/machine/fdm_u1.json",
        {
            "type": "machine",
            "name": "fdm_u1",
            "instantiation": "false",
            "nozzle_diameter": ["0.4"],
            "printable_area": ["0x0", "270x0", "270x270", "0x270"],
            "printable_height": "270",
            "machine_max_acceleration_x": ["20000"],
        },
    )
    _json(
        root,
        "Snapmaker/machine/Snapmaker U1 (0.4 nozzle).json",
        {
            "type": "machine",
            "name": "Snapmaker U1 (0.4 nozzle)",
            "inherits": "fdm_u1",
            "instantiation": "true",
            "printer_model": "Snapmaker U1",
        },
    )
    _json(
        root,
        "Snapmaker/machine/Other Printer 0.6.json",
        {
            "type": "machine",
            "name": "Other Printer 0.6",
            "instantiation": "true",
            "printer_model": "Other",
            "nozzle_diameter": ["0.6"],
        },
    )
    _json(
        root,
        "Snapmaker/process/fdm_process_common.json",
        {
            "type": "process",
            "name": "fdm_process_common",
            "instantiation": "false",
            "layer_height": "0.2",
            "sparse_infill_density": "15%",
            "wipe_tower_filament": "0",
        },
    )
    for name in (
        "0.20 Standard @Snapmaker U1 (0.4 nozzle)",
        "0.16 High Quality @Snapmaker U1 (0.4 nozzle)",
    ):
        _json(
            root,
            f"Snapmaker/process/{name}.json",
            {
                "type": "process",
                "name": name,
                "inherits": "fdm_process_common",
                "instantiation": "true",
                "layer_height": name[:4],
                "compatible_printers": ["Snapmaker U1 (0.4 nozzle)"],
            },
        )
    _json(
        root,
        "Snapmaker/process/0.30 Other.json",
        {
            "type": "process",
            "name": "0.30 Other",
            "instantiation": "true",
            "compatible_printers": ["Other Printer 0.6"],
        },
    )
    _json(
        root,
        "Snapmaker/filament/Generic PLA.json",
        {
            "type": "filament",
            "name": "Generic PLA",
            "instantiation": "true",
            "filament_type": ["PLA"],
            "nozzle_temperature": ["210"],
        },
    )
    _json(
        root,
        "OrcaFilamentLibrary/filament/Crash.json",
        {"type": "filament", "name": "Crash", "instantiation": "true"},
    )
    presets.build_index(root)
    presets._index.cache_clear()  # noqa: SLF001
    return root


@pytest.fixture
def fake_install(monkeypatch):
    """Installs unpack the fake slicer instead of downloading one."""

    def release(family, tag):
        return installer.Release(
            tag=tag,
            version=installer.version_of(tag),
            name=tag,
            published_at=None,
            prerelease=False,
            html_url=f"https://github.com/{family.repo}/releases/tag/{tag}",
            asset_name="Snapmaker_Orca_Linux_ubuntu_2404_V2.3.5.zip",
            asset_url="https://example.test/slicer.zip",
            size=1,
            sha256="ab" * 32,
        )

    def install_files(_url, _expected, target):
        fake_slicer(target)
        return "ab" * 32, 1

    monkeypatch.setattr(installer, "release", release)
    monkeypatch.setattr(installer, "install_files", install_files)


def _run_jobs(db) -> None:
    """What the worker would do with the queued install and slices."""
    for v in db.scalars(
        select(SlicerVersion).where(SlicerVersion.status == SlicerStatus.INSTALLING)
    ).all():
        service.install(db, v.id)
    for job in db.scalars(select(SliceJob).where(SliceJob.status == "queued")).all():
        service.execute(db, job.id)


def _install(client, db, admin, tag: str = "v2.3.5") -> dict:
    r = client.post(
        "/api/v1/admin/slicers",
        headers=auth(admin),
        json={"family": "snapmaker-orca", "tag": tag},
    )
    assert r.status_code == 202, r.text
    _run_jobs(db)
    return r.json()


# --------------------------------------------------------------------------
# Installing.
# --------------------------------------------------------------------------


def test_an_install_is_tested_then_activated(client, db, make_user, fake_install):
    admin = make_user("root", admin=True)
    first = _install(client, db, admin)
    assert first["status"] == "installing"
    v = db.get(SlicerVersion, uuid.UUID(first["id"]))
    assert v is not None
    db.refresh(v)
    # The first good version of a family becomes the active one.
    assert v.status is SlicerStatus.ACTIVE, (v.error, v.test_result)
    assert v.test_result is not None
    assert v.test_result["ok"]
    assert v.test_result["seconds"] == 469
    assert v.sha256 == "ab" * 32
    assert presets.version_root(v.folder).joinpath("AppRun").is_file()

    again = client.post(
        "/api/v1/admin/slicers",
        headers=auth(admin),
        json={"family": "snapmaker-orca", "tag": "v2.3.5"},
    )
    assert again.status_code == 409

    second = _install(client, db, admin, "v2.4.3")
    newer = db.get(SlicerVersion, uuid.UUID(second["id"]))
    assert newer is not None
    db.refresh(newer)
    assert newer.status is SlicerStatus.INSTALLED  # tested, not switched to

    listing = client.get("/api/v1/admin/slicers", headers=auth(admin)).json()
    snap = next(f for f in listing if f["key"] == "snapmaker-orca")
    assert snap["active"]["version"] == "2.3.5"
    assert {x["version"] for x in snap["versions"]} == {"2.3.5", "2.4.3"}

    refused = client.delete(f"/api/v1/admin/slicers/{v.id}", headers=auth(admin))
    assert refused.status_code == 409
    switched = client.post(
        f"/api/v1/admin/slicers/{newer.id}/activate", headers=auth(admin)
    )
    assert switched.json()["status"] == "active"
    db.refresh(v)
    assert v.status is SlicerStatus.INSTALLED  # kept, to roll back to
    gone = client.delete(f"/api/v1/admin/slicers/{v.id}", headers=auth(admin))
    assert gone.status_code == 204
    assert not presets.version_root(v.folder).exists()


def test_a_version_whose_test_slice_fails_is_not_kept(
    client, db, make_user, fake_install, monkeypatch
):
    monkeypatch.setitem(
        FAMILIES, "snapmaker-orca", dataclasses.replace(FAMILY, test_filament="Crash")
    )
    admin = make_user("root", admin=True)
    body = _install(client, db, admin)
    v = db.get(SlicerVersion, uuid.UUID(body["id"]))
    assert v is not None
    db.refresh(v)
    assert v.status is SlicerStatus.FAILED
    assert "crashed" in (v.error or "")
    assert not presets.version_root(v.folder).exists()


def test_only_admins_manage_slicers(client, db, make_user):
    user = make_user("bea")
    assert client.get("/api/v1/admin/slicers", headers=auth(user)).status_code == 403
    assert client.get("/api/v1/slicers", headers=auth(user)).status_code == 200


def test_release_files_are_matched_per_family():
    names = {
        "snapmaker-orca": "Snapmaker_Orca_Linux_ubuntu_2404_V2.3.5.zip",
        "bambu-studio": "BambuStudio_ubuntu24.04-v02.09.02.65-20261208142859.AppImage",
    }
    for key, name in names.items():
        assert FAMILIES[key].asset.match(name), key
    assert not FAMILIES["bambu-studio"].asset.match(
        "BambuStudio_ubu22-v02.09.02.62-20261124164959.AppImage"
    )
    assert installer.version_of("v02.09.02.65") == "02.09.02.65"


def test_only_a_real_appimage_is_unpacked(tmp_path):
    bogus = tmp_path / "x.AppImage"
    bogus.write_bytes(b"#!/bin/sh\necho hi\n")
    with pytest.raises(installer.InstallError):
        installer.squashfs_offset(bogus)
    archive = tmp_path / "two.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("a.AppImage", "a")
        z.writestr("b.AppImage", "b")
    with pytest.raises(installer.InstallError):
        installer.appimage_from_zip(archive, tmp_path)


# --------------------------------------------------------------------------
# Presets.
# --------------------------------------------------------------------------


@pytest.fixture
def profiles(repo: Path) -> Path:
    """The catalog's own presets, and a project saved with them."""
    keycaps = {
        "type": "process",
        "name": "0.16 High Quality @Snapmaker U1 (0.4 nozzle) - Keycaps",
        "inherits": "0.16 High Quality @Snapmaker U1 (0.4 nozzle)",
        "from": "User",
        "sparse_infill_density": "100%",
        "wipe_tower_filament": "0",
    }
    pink = {
        "type": "filament",
        "name": "PLA Pure - Milky Pink",
        "inherits": "Generic PLA",
        "from": "User",
        "default_filament_colour": ["#FF8899"],
    }
    write(
        repo,
        "profiles/snapmaker-orca/default/process/Keycaps.json",
        json.dumps(keycaps),
    )
    write(repo, "profiles/snapmaker-orca/default/process/Keycaps.info", "sync = x")
    write(repo, "profiles/snapmaker-orca/default/filament/Pink.json", json.dumps(pink))
    saved = {
        "printer_settings_id": "Snapmaker U1 (0.4 nozzle)",
        "print_settings_id": keycaps["name"],
        "filament_settings_id": [pink["name"]],
        "filament_colour": ["#FF8899"],
        "filament_type": ["PLA"],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
        z.writestr("Metadata/project_settings.config", json.dumps(saved))
        z.writestr(
            "Metadata/model_settings.config",
            '<config><plate><metadata key="plater_id" value="1"/></plate>'
            '<object id="1"><metadata key="extruder" value="1"/></object></config>',
        )
    path = repo / "models/keycaps/j/J.3mf"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.getvalue())
    return repo


def _owner(db, catalog) -> User:
    owner_id = db.scalar(
        select(CatalogMember.user_id).where(CatalogMember.catalog_id == catalog.id)
    )
    user = db.get(User, owner_id)
    assert user is not None
    return user


@pytest.fixture
def ready(client, db, make_user, gh_catalog, profiles, fake_install) -> ProjectFile:  # noqa: PLR0913, PLR0917 — the whole setup
    admin = make_user("root", admin=True)
    _install(client, db, admin)
    do_sync(db, gh_catalog, profiles)
    project = live(db, gh_catalog)["keycaps/j"]
    f = db.scalar(
        select(ProjectFile).where(
            ProjectFile.project_id == project.id, ProjectFile.rel_path == "J.3mf"
        )
    )
    assert f is not None
    return f


def test_a_catalog_preset_is_flattened_for_the_command_line(
    client, db, gh_catalog, ready
):
    del ready
    v = service.active_version(db, "snapmaker-orca")
    assert v is not None
    ctx = presets.Context(db, gh_catalog.id, v.family, v.folder)
    own = {p.name: p for p in presets.catalog_presets(db, gh_catalog.id, v.family)}
    assert set(own) == {
        "0.16 High Quality @Snapmaker U1 (0.4 nozzle) - Keycaps",
        "PLA Pure - Milky Pink",
    }
    keycaps = own["0.16 High Quality @Snapmaker U1 (0.4 nozzle) - Keycaps"]
    r = presets.resolve(ctx, "process", f"asset:{keycaps.asset_id}")
    cli = presets.for_cli(r)
    # Its own value, its parent's, and the grandparent's all arrive.
    assert cli["sparse_infill_density"] == "100%"
    assert cli["layer_height"] == "0.16"
    assert cli["compatible_printers"] == ["Snapmaker U1 (0.4 nozzle)"]
    assert cli["from"] == "User"
    assert cli["inherits"] == "0.16 High Quality @Snapmaker U1 (0.4 nozzle)"
    assert "wipe_tower_filament" not in cli  # "0" crashes the CLI

    machine = presets.for_cli(
        presets.resolve(ctx, "machine", "system:Snapmaker U1 (0.4 nozzle)")
    )
    assert machine["from"] == "system"
    assert "inherits" not in machine
    assert machine["machine_max_acceleration_x"] == ["20000"]


def test_presets_are_filtered_by_the_machine(client, db, gh_catalog, ready):
    del ready
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/catalogs/{gh_catalog.id}/slicing/presets"
    machines = client.get(url, headers=headers, params={"family": "snapmaker-orca"})
    assert machines.status_code == 200, machines.text
    assert machines.json()["machines"] == []  # nothing of the slicer's until chosen

    choice_url = f"/api/v1/catalogs/{gh_catalog.id}/slicing/choice"
    offered = client.get(
        choice_url, headers=headers, params={"family": "snapmaker-orca"}
    )
    assert offered.json()["all_machines"] == [
        "Other Printer 0.6",
        "Snapmaker U1 (0.4 nozzle)",
    ]  # visible only
    assert offered.json()["all_processes"] == []  # no machine chosen yet
    saved = client.put(
        choice_url,
        headers=headers,
        params={"family": "snapmaker-orca"},
        json={
            "machines": ["Snapmaker U1 (0.4 nozzle)"],
            "processes": ["0.20 Standard @Snapmaker U1 (0.4 nozzle)"],
            "filaments": ["Generic PLA"],
        },
    ).json()
    assert "0.20 Standard @Snapmaker U1 (0.4 nozzle)" in saved["all_processes"]
    assert "0.30 Other" not in saved["all_processes"]  # does not suit the U1
    names = [
        m["name"]
        for m in client.get(
            url, headers=headers, params={"family": "snapmaker-orca"}
        ).json()["machines"]
    ]
    assert names == ["Snapmaker U1 (0.4 nozzle)"]

    u1 = client.get(
        url,
        headers=headers,
        params={
            "family": "snapmaker-orca",
            "machine": "system:Snapmaker U1 (0.4 nozzle)",
        },
    ).json()
    processes = [p["name"] for p in u1["processes"]]
    assert processes[0].endswith("- Keycaps")  # the catalog's first
    assert "0.30 Other" not in processes
    assert u1["machine"]["facts"]["bed"] == [270.0, 270.0]
    filaments = {p["name"]: p for p in u1["filaments"]}
    assert filaments["PLA Pure - Milky Pink"]["facts"]["color"] == "#FF8899"
    assert "Generic PLA" in filaments
    system = [p["name"] for p in u1["processes"] if p["source"] == "system"]
    assert system == ["0.20 Standard @Snapmaker U1 (0.4 nozzle)"]  # only the chosen


# --------------------------------------------------------------------------
# Slicing.
# --------------------------------------------------------------------------


def test_a_file_opens_in_the_lab_with_its_own_presets(
    client, db, make_user, gh_catalog, ready
):
    f = ready
    headers = auth(_owner(db, gh_catalog))
    lab = client.get(
        "/api/v1/lab/source",
        headers=headers,
        params={"kind": "project", "file_id": str(f.id)},
    )
    assert lab.status_code == 200, lab.text
    body = lab.json()
    assert body["file"]["project_path"] == "keycaps/j"
    assert body["family"] == "snapmaker-orca"
    assert body["machine"] == "system:Snapmaker U1 (0.4 nozzle)"
    assert body["process"].startswith("asset:")
    assert body["filaments"][0].startswith("asset:")
    assert body["slots"] == [
        {
            "slot": 1,
            "color": "#FF8899",
            "type": "PLA",
            "preset": "PLA Pure - Milky Pink",
            "used": True,
        }
    ]

    stranger = make_user("eve")
    hidden = client.get(
        "/api/v1/lab/source",
        headers=auth(stranger),
        params={"kind": "project", "file_id": str(f.id)},
    )
    assert hidden.status_code == 404


def test_a_slice_runs_caches_and_downloads(client, db, gh_catalog, ready):
    f = ready
    headers = auth(_owner(db, gh_catalog))
    lab = client.get(
        "/api/v1/lab/source",
        headers=headers,
        params={"kind": "project", "file_id": str(f.id)},
    ).json()
    body = {
        "file_kind": "project",
        "file_id": str(f.id),
        "family": "snapmaker-orca",
        "machine": lab["machine"],
        "process": lab["process"],
        "filaments": lab["filaments"],
    }
    started = client.post("/api/v1/slices", headers=headers, json=body)
    assert started.status_code == 202, started.text
    job = started.json()
    assert job["status"] == "queued"
    service.execute(db, uuid.UUID(job["id"]))

    done = client.get(f"/api/v1/slices/{job['id']}", headers=headers).json()
    assert done["status"] == "done", (done["error"], done["log_tail"])
    assert done["summary"]["seconds"] == 469
    assert done["summary"]["grams"] == 2.08
    assert "per_plate" not in done["summary"]
    assert [p["plate"] for p in done["plates"]] == [1]
    assert done["plates"][0]["seconds"] == 469
    assert done["plates"][0]["cost"] == done["cost"]  # the only plate
    assert done["presets"]["process"]["name"].endswith("- Keycaps")
    names = {x["name"]: x for x in done["files"]}
    assert set(names) == {"J.gcode.3mf", "plate_1.gcode"}
    assert names["plate_1.gcode"]["plate"] == 1

    link = client.post(
        f"/api/v1/slice-files/{names['J.gcode.3mf']['id']}/link", headers=headers
    ).json()
    got = client.get("/api/v1" + link["url"])
    assert got.status_code == 200
    with zipfile.ZipFile(io.BytesIO(got.content)) as z:
        seen = json.loads(z.read("Metadata/piezario-seen.json"))
    process = seen["seen"]["process.json"]
    assert process["sparse_infill_density"] == "100%"
    assert seen["seen"]["filament_1.json"]["nozzle_temperature"] == ["210"]
    assert seen["args"][-1] == "input.3mf"

    again = client.post("/api/v1/slices", headers=headers, json=body)
    assert again.json()["cache_hit"]
    assert again.json()["id"] == job["id"]

    history = client.get(
        "/api/v1/lab/slices",
        headers=headers,
        params={"kind": "project", "file_id": str(f.id)},
    ).json()
    assert [h["id"] for h in history] == [job["id"]]


def test_a_crashing_slice_fails_with_a_message(client, db, gh_catalog, ready):
    f = ready
    headers = auth(_owner(db, gh_catalog))
    started = client.post(
        "/api/v1/slices",
        headers=headers,
        json={
            "file_kind": "project",
            "file_id": str(f.id),
            "family": "snapmaker-orca",
            "machine": "system:Snapmaker U1 (0.4 nozzle)",
            "process": "system:0.20 Standard @Snapmaker U1 (0.4 nozzle)",
            "filaments": ["system:Crash"],
        },
    ).json()
    service.execute(db, uuid.UUID(started["id"]))
    failed = client.get(f"/api/v1/slices/{started['id']}", headers=headers).json()
    assert failed["status"] == "failed"
    assert "crashed" in failed["error"]
    assert failed["files"] == []


def test_a_bad_preset_reference_is_refused(client, db, gh_catalog, ready):
    f = ready
    headers = auth(_owner(db, gh_catalog))
    r = client.post(
        "/api/v1/slices",
        headers=headers,
        json={
            "file_kind": "project",
            "file_id": str(f.id),
            "family": "snapmaker-orca",
            "machine": "system:No Such Printer",
            "process": "system:x",
            "filaments": ["system:Generic PLA"],
        },
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "SLICE_PRESET_INVALID"


def test_no_active_slicer_is_explained(client, db, gh_catalog, profiles):
    do_sync(db, gh_catalog, profiles)
    project = live(db, gh_catalog)["keycaps/j"]
    f = db.scalar(select(ProjectFile).where(ProjectFile.project_id == project.id))
    assert f is not None
    r = client.post(
        "/api/v1/slices",
        headers=auth(_owner(db, gh_catalog)),
        json={
            "file_kind": "project",
            "file_id": str(f.id),
            "family": "snapmaker-orca",
            "machine": "system:a",
            "process": "system:b",
            "filaments": ["system:c"],
        },
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "SLICER_NOT_INSTALLED"


def test_the_fake_slicer_is_not_left_behind(tmp_path):
    root = fake_slicer(tmp_path / "s")
    assert (root / presets.INDEX_NAME).is_file()
    shutil.rmtree(root)


GENERATED_MODEL = (
    '<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter">'
    '<metadata name="Application">BambuStudio-1.0.0.0</metadata></model>'
)


def _generated_3mf(path: Path) -> None:
    """What the catalog's bambu3mf.py writes: plates, no project settings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", GENERATED_MODEL)
        z.writestr(
            "Metadata/model_settings.config",
            '<config><plate><metadata key="plater_id" value="1"/>'
            '<metadata key="plater_name" value="Swatch"/></plate></config>',
        )


@pytest.fixture
def generated(profiles: Path) -> Path:
    _generated_3mf(profiles / "models/swatch/card/card.3mf")
    write(profiles, "models/swatch/card/old.gcode.3mf", "x")
    with zipfile.ZipFile(profiles / "models/swatch/card/old.gcode.3mf", "w") as z:
        z.writestr("Metadata/plate_1.gcode", "G1 X1")
    return profiles


def test_a_generated_3mf_gets_project_settings(
    client, db, gh_catalog, generated, ready
):
    del ready  # installed and synced; sync again with the generated files
    do_sync(db, gh_catalog, generated)
    project = live(db, gh_catalog)["swatch/card"]
    files = {
        f.rel_path: f
        for f in db.scalars(
            select(ProjectFile).where(ProjectFile.project_id == project.id)
        )
    }
    headers = auth(_owner(db, gh_catalog))
    body = {
        "file_kind": "project",
        "file_id": str(files["card.3mf"].id),
        "family": "snapmaker-orca",
        "machine": "system:Snapmaker U1 (0.4 nozzle)",
        "process": "system:0.20 Standard @Snapmaker U1 (0.4 nozzle)",
        "filaments": ["system:Generic PLA", "system:Generic PLA"],
    }
    job = client.post("/api/v1/slices", headers=headers, json=body).json()
    service.execute(db, uuid.UUID(job["id"]))
    done = client.get(f"/api/v1/slices/{job['id']}", headers=headers).json()
    assert done["status"] == "done", done["error"]
    out = next(f for f in done["files"] if f["name"].endswith(".gcode.3mf"))
    link = client.post(f"/api/v1/slice-files/{out['id']}/link", headers=headers).json()
    with zipfile.ZipFile(io.BytesIO(client.get("/api/v1" + link["url"]).content)) as z:
        project_cfg = json.loads(z.read("Metadata/piezario-seen.json"))["project"]
    assert project_cfg["printer_settings_id"] == "Snapmaker U1 (0.4 nozzle)"
    assert project_cfg["filament_settings_id"] == ["Generic PLA", "Generic PLA"]
    assert project_cfg["nozzle_temperature"] == ["210", "210"]  # once per slot
    assert project_cfg["printable_height"] == "270"

    sliced = client.post(
        "/api/v1/slices",
        headers=headers,
        json={**body, "file_id": str(files["old.gcode.3mf"].id)},
    )
    assert sliced.status_code == 422
    assert sliced.json()["error"]["code"] == "SLICE_ALREADY_SLICED"
    listed = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/lab/files",
        headers=headers,
        params={"q": "swatch"},
    ).json()
    assert [f["rel_path"] for f in listed] == ["card.3mf"]


def test_a_files_settings_give_way_to_the_presets(tmp_path):
    """What the presets leave unsaid must not come from another printer."""
    machine = {"name": "U1", "printer_model": "Snapmaker U1"}
    files = [machine, {"name": "std", "layer_height": "0.2"}, {"name": "PLA"}]
    path = tmp_path / "foreign.3mf"

    def write_settings(**settings) -> None:
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("3D/3dmodel.model", GENERATED_MODEL)
            z.writestr("Metadata/project_settings.config", json.dumps(settings))

    write_settings(
        printer_model="Bambu Lab A1",
        curr_bed_type="Cool Plate",
        printer_structure="i3",
        filament_colour=["#FF8899"],
    )
    # Another printer's plate says nothing; this printer's own does.
    assert prepare.bed_type(path, machine) == "Textured PEI Plate"
    usual = machine | {"default_bed_type": "High Temp Plate"}
    assert prepare.bed_type(path, usual) == "High Temp Plate"
    assert prepare.prepare(path, files)
    with zipfile.ZipFile(path) as z:
        assert z.namelist().count("Metadata/project_settings.config") == 1
        cfg = json.loads(z.read("Metadata/project_settings.config"))
    assert "printer_structure" not in cfg
    assert cfg["printer_settings_id"] == "U1"
    assert cfg["filament_colour"] == ["#FF8899"]  # the part's own

    write_settings(printer_model="Snapmaker U1", curr_bed_type="Cool Plate")
    assert prepare.bed_type(path, usual) == "Cool Plate"
    assert prepare.bed_type(tmp_path / "part.stl", machine) == "Textured PEI Plate"

    plain = tmp_path / "plain.3mf"
    with zipfile.ZipFile(plain, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
    assert not prepare.prepare(plain, files)


def test_a_renamed_parent_is_followed(client, db, gh_catalog, ready):
    """A preset saved with an older version names its parent's old name."""
    del ready
    v = service.active_version(db, "snapmaker-orca")
    assert v is not None
    root = presets.version_root(v.folder)
    old = (
        root
        / presets.PROFILES
        / "Snapmaker/process/0.16 High Quality @Snapmaker U1 (0.4 nozzle).json"
    )
    data = json.loads(old.read_text())
    old.unlink()
    data["name"] = "0.16mm Standard @Snapmaker U1 (0.4 nozzle)"
    data["renamed_from"] = (
        "0.16 Optimal @Snapmaker U1 (0.4 nozzle);"
        "0.16 High Quality @Snapmaker U1 (0.4 nozzle)"
    )
    renamed = old.with_name("0.16mm Standard @Snapmaker U1 (0.4 nozzle).json")
    renamed.write_bytes(
        b"\xef\xbb\xbf" + json.dumps(data).encode()
    )  # with a BOM, as some ship
    presets.build_index(root)
    presets._index.cache_clear()  # noqa: SLF001
    ctx = presets.Context(db, gh_catalog.id, v.family, v.folder)
    keycaps = next(
        p
        for p in presets.catalog_presets(db, gh_catalog.id, v.family)
        if p.kind == "process"
    )
    cli = presets.for_cli(presets.resolve(ctx, "process", f"asset:{keycaps.asset_id}"))
    assert cli["inherits"] == "0.16mm Standard @Snapmaker U1 (0.4 nozzle)"
    assert cli["layer_height"] == "0.16"
    system = presets.resolve(
        ctx, "process", "system:0.16 High Quality @Snapmaker U1 (0.4 nozzle)"
    )
    assert system.name == "0.16mm Standard @Snapmaker U1 (0.4 nozzle)"


def test_a_vendor_rename_beats_another_vendor_keeping_the_name(
    client, db, gh_catalog, ready
):
    """Snapmaker renamed its "Generic PLA"; Bambu's still has that name."""
    del ready
    v = service.active_version(db, "snapmaker-orca")
    assert v is not None
    root = presets.version_root(v.folder)
    ours = root / presets.PROFILES / "Snapmaker/filament/Generic PLA.json"
    data = json.loads(ours.read_text())
    ours.unlink()
    data |= {
        "name": "Generic PLA @U1 0.4 nozzle",
        "renamed_from": "Generic PLA",
        "compatible_printers": ["Snapmaker U1 (0.4 nozzle)"],
    }
    _json(root, "Snapmaker/filament/Generic PLA @U1 0.4 nozzle.json", data)
    _json(
        root,
        "BBL/filament/Generic PLA.json",
        {
            "type": "filament",
            "name": "Generic PLA",
            "instantiation": "true",
            "compatible_printers": ["Bambu Lab P1S 0.4 nozzle"],
        },
    )
    presets.build_index(root)
    presets._index.cache_clear()  # noqa: SLF001
    headers = auth(_owner(db, gh_catalog))
    client.put(
        f"/api/v1/catalogs/{gh_catalog.id}/slicing/choice",
        headers=headers,
        params={"family": "snapmaker-orca"},
        json={"machines": ["Snapmaker U1 (0.4 nozzle)"]},
    )
    u1 = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/slicing/presets",
        headers=headers,
        params={
            "family": "snapmaker-orca",
            "machine": "system:Snapmaker U1 (0.4 nozzle)",
        },
    ).json()
    pink = next(f for f in u1["filaments"] if f["name"] == "PLA Pure - Milky Pink")
    ctx = presets.Context(db, gh_catalog.id, v.family, v.folder)
    cli = presets.for_cli(presets.resolve(ctx, "filament", pink["ref"], "Snapmaker"))
    assert cli["inherits"] == "Generic PLA @U1 0.4 nozzle"


def test_a_generated_3mf_shows_its_own_colours(tmp_path, monkeypatch):
    """Colours come from the 3MF material tags when there are no settings."""
    monkeypatch.setattr(inspect3mf, "CHUNK", 37)  # tags split across reads
    path = tmp_path / "card.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "3D/3dmodel.model",
            '<model><metadata name="Application">BambuStudio-1.0.0.0</metadata>'
            '<resources><basematerials id="5">'
            '<base name="Card" displaycolor="#FFFFFFFF"/>'
            '<base name="Text" displaycolor="#16c344FF"/></basematerials>'
            '<object id="1" type="model" pid="5" pindex="0"><mesh/></object>'
            '<object id="2" type="model" pid="5" pindex="1"><mesh/></object>'
            '<object id="4" type="model"/></resources></model>',
        )
        z.writestr(
            "Metadata/model_settings.config",
            '<config><object id="4"><metadata key="extruder" value="1"/>'
            '<part id="1" subtype="normal_part"><metadata key="extruder" value="1"/>'
            '</part><part id="2" subtype="normal_part">'
            '<metadata key="extruder" value="3"/></part></object>'
            "<plate></plate></config>",
        )
    with path.open("rb") as handle:
        slots = inspect3mf.inspect(handle).slots
    assert [s.color for s in slots] == ["#FFFFFF", None, "#16C344"]
    assert [s.used for s in slots] == [True, False, True]

    files = [{"name": n} for n in ("machine", "process", "a", "b", "c")]
    assert prepare.prepare(path, files)
    with zipfile.ZipFile(path) as z:
        cfg = json.loads(z.read("Metadata/project_settings.config"))
    assert cfg["filament_colour"] == ["#FFFFFF", "#F2754E", "#16C344"]


def test_each_plate_reports_its_own_print(tmp_path):
    path = tmp_path / "two.gcode.3mf"

    def plate(n: int, seconds: int, name: str, slots: str) -> str:
        return (
            f'<plate><metadata key="index" value="{n}"/>'
            f'<metadata key="prediction" value="{seconds}"/>'
            f'<metadata key="weight" value="{n}.5"/>'
            f'<object identify_id="8" name="{name}" skipped="false" />{slots}</plate>'
        )

    one = '<filament id="3" type="PLA" color="#FEC600" used_m="38" used_g="113" />'
    two = one + '<filament id="4" type="PLA" color="#000000" used_m="1" used_g="1" />'
    gcode = """T0
;TYPE:Custom
G1 X5 E3
T2 ; the first part's filament
;TYPE:Outer wall
G1 X1 Y1 E.5
T3
G1 X2 Y1 E1.5
T2
G1 X3 Y3
G1 X2 Y1 E1.5
; total layers count = 699
; estimated printing time (normal mode) = 3h 36m 58s
; estimated first layer printing time (normal mode) = 1m 18s
"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "Metadata/slice_info.config",
            "<config>" + plate(2, 13018, "Body", two) + plate(1, 60, "Tip", one),
        )
        z.writestr("Metadata/plate_2.gcode", gcode)
    with path.open("rb") as handle:
        tip, body = slice_plates.read(handle)
    assert (tip["plate"], tip["names"], tip["seconds"]) == (1, ["Tip"], 60)
    assert "prepare_seconds" not in tip  # no G-code to read it from
    assert body["seconds"] == 13018
    assert body["prepare_seconds"] == 78
    assert body["layers"] == 699
    assert body["filament_changes"] == 2
    assert [f["slot"] for f in body["filaments"]] == [3, 4]


def test_the_default_presets_come_first(client, db, make_user, gh_catalog, ready):
    del ready
    headers = auth(_owner(db, gh_catalog))
    base = f"/api/v1/catalogs/{gh_catalog.id}/slicing"
    family = {"family": "snapmaker-orca"}
    u1 = family | {"machine": "system:Snapmaker U1 (0.4 nozzle)"}
    name = "0.20 Standard @Snapmaker U1 (0.4 nozzle)"

    def offered():
        return client.get(f"{base}/presets", headers=headers, params=u1).json()

    assert offered()["default_process"] is None
    body = {"process": name}
    saved = client.put(f"{base}/default", headers=headers, params=family, json=body)
    assert saved.status_code == 204, saved.text
    assert offered()["default_process"] is None  # not one the catalog offers

    choice = {"machines": ["Snapmaker U1 (0.4 nozzle)"], "processes": [name]}
    client.put(f"{base}/choice", headers=headers, params=family, json=choice)
    assert offered()["default_process"] == f"system:{name}"  # kept by the choice

    keycaps = next(p for p in offered()["processes"] if p["source"] == "catalog")
    body = {"process": keycaps["name"]}
    client.put(f"{base}/default", headers=headers, params=family, json=body)
    assert offered()["default_process"] == keycaps["ref"]

    pink = {"filament": "PLA Pure - Milky Pink"}
    client.put(f"{base}/default", headers=headers, params=family, json=pink)
    both = offered()
    assert both["default_process"] == keycaps["ref"]  # not named, not touched
    refs = {f["name"]: f["ref"] for f in both["filaments"]}
    assert both["default_filament"] == refs["PLA Pure - Milky Pink"]
    none = {"filament": None}
    client.put(f"{base}/default", headers=headers, params=family, json=none)
    assert offered()["default_filament"] is None

    stranger = auth(make_user("eve"))
    denied = client.put(f"{base}/default", headers=stranger, params=family, json=body)
    assert denied.status_code == 404


def test_a_project_has_its_own_defaults(client, db, make_user, gh_catalog, ready):
    headers = auth(_owner(db, gh_catalog))
    project = ready.project_id
    family = {"family": "snapmaker-orca"}
    url = f"/api/v1/projects/{project}/slicing/default"

    def offered(**extra):
        params = family | {"machine": "system:Snapmaker U1 (0.4 nozzle)"} | extra
        catalog = f"/api/v1/catalogs/{gh_catalog.id}/slicing/presets"
        return client.get(catalog, headers=headers, params=params)

    own = offered().json()
    keycaps = next(p for p in own["processes"] if p["source"] == "catalog")
    pink = next(f for f in own["filaments"] if f["name"] == "PLA Pure - Milky Pink")

    def put(body, who=headers):
        return client.put(url, headers=who, params=family, json=body)

    assert put({"process": keycaps["name"]}).status_code == 204
    put({"filaments": {"2": pink["name"], "3": "Not one we have"}})
    mine = offered(project=str(project)).json()
    assert mine["project_process"] == keycaps["ref"]  # kept by the second call
    assert mine["project_filaments"] == {"2": pink["ref"]}
    assert mine["default_process"] is None  # the catalog's is its own
    assert offered().json()["project_process"] is None  # nor without the project

    put({"process": None, "filaments": {"2": None}})
    cleared = offered(project=str(project)).json()
    assert (cleared["project_process"], cleared["project_filaments"]) == (None, {})

    assert put({"process": "x"}, auth(make_user("eve"))).status_code == 404
    assert put({"filaments": {"0": "x"}}).status_code == 422


def test_a_process_can_need_a_filament_of_its_own(client, db, gh_catalog, ready):
    """Supports with a second material, on a file that uses one."""
    v = service.active_version(db, "snapmaker-orca")
    assert v is not None
    root = presets.version_root(v.folder)
    name = "0.20 Standard @Snapmaker U1 (0.4 nozzle)"
    process = root / presets.PROFILES / f"Snapmaker/process/{name}.json"
    data = json.loads(process.read_text())
    data |= {"enable_support": "1", "support_interface_filament": "2"}
    process.write_text(json.dumps(data))

    headers = auth(_owner(db, gh_catalog))
    body = {
        "file_kind": "project",
        "file_id": str(ready.id),
        "family": "snapmaker-orca",
        "machine": "system:Snapmaker U1 (0.4 nozzle)",
        "process": f"system:{name}",
        "filaments": ["system:Generic PLA"],
    }
    refused = client.post("/api/v1/slices", headers=headers, json=body)
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "SLICE_FILAMENT_MISSING"

    body["filaments"] *= 2
    job = client.post("/api/v1/slices", headers=headers, json=body).json()
    service.execute(db, uuid.UUID(job["id"]))
    done = client.get(f"/api/v1/slices/{job['id']}", headers=headers).json()
    assert done["status"] == "done", done["error"]
    out = next(f for f in done["files"] if f["name"].endswith(".gcode.3mf"))
    link = client.post(f"/api/v1/slice-files/{out['id']}/link", headers=headers).json()
    with zipfile.ZipFile(io.BytesIO(client.get("/api/v1" + link["url"]).content)) as z:
        args = json.loads(z.read("Metadata/piezario-seen.json"))["args"]
    # The file's own colour, and a stand-in that differs from it.
    assert args[args.index("--filament-colour") + 1] == "#FF8899;#3B82F6"


def test_filament_uses_follow_what_is_turned_on():
    asks = {"support_interface_filament": "2", "wipe_tower_filament": "3"}
    assert presets.filament_uses(asks) == {}
    assert presets.filament_uses(asks | {"enable_support": "1"}) == {
        2: ["support_interface"]
    }
    assert presets.filament_uses({"wall_filament": "0", "support_filament": 0}) == {}


def test_a_printed_slice_is_remembered(client, db, make_user, gh_catalog, ready):
    headers = auth(_owner(db, gh_catalog))
    body = {
        "file_kind": "project",
        "file_id": str(ready.id),
        "family": "snapmaker-orca",
        "machine": "system:Snapmaker U1 (0.4 nozzle)",
        "filaments": ["system:Generic PLA"],
    }
    ids = []
    for name in ("0.20 Standard", "0.16 High Quality"):
        process = f"system:{name} @Snapmaker U1 (0.4 nozzle)"
        job = client.post(
            "/api/v1/slices", headers=headers, json=body | {"process": process}
        ).json()
        ids.append(job["id"])
    first, second = (f"/api/v1/slices/{i}" for i in ids)
    early = client.post(f"{first}/prints", headers=headers)
    assert early.json()["error"]["code"] == "SLICE_NOT_READY"
    for i in ids:
        service.execute(db, uuid.UUID(i))

    def order():
        params = {"kind": "project", "file_id": str(ready.id)}
        past = client.get("/api/v1/lab/slices", headers=headers, params=params).json()
        return [p["id"] for p in past]

    assert order() == ids[::-1]  # the latest
    assert client.post(f"{first}/prints", headers=headers).json()["prints"] == 1
    assert client.post(f"{first}/prints", headers=headers).json()["prints"] == 2
    assert order() == ids  # the most printed
    undone = client.delete(f"{first}/prints/latest", headers=headers).json()
    assert undone["prints"] == 1
    assert undone["last_printed_at"]

    note = {"body": "  Came out clean on the U1  "}
    said = client.post(f"{first}/comments", headers=headers, json=note).json()
    (comment,) = said["comments"]
    assert comment["body"] == "Came out clean on the U1"
    assert comment["mine"]
    blank = client.post(f"{first}/comments", headers=headers, json={"body": "  "})
    assert blank.status_code == 422
    stranger = auth(make_user("eve"))
    assert client.post(f"{first}/prints", headers=stranger).status_code == 404

    # A name keeps it too, until it is taken away.
    named = client.patch(second, headers=headers, json={"name": "  Thin walls "})
    assert named.json()["name"] == "Thin walls"
    assert client.patch(second, headers=stranger, json={"name": "x"}).status_code == 404
    later = utcnow() + dt.timedelta(days=400)
    service.expire(db, later)
    assert client.get(second, headers=headers).json()["files"]
    unnamed = client.patch(second, headers=headers, json={"name": " "})
    assert unnamed.json()["name"] is None

    service.expire(db, later)  # not the one that was printed
    assert client.get(first, headers=headers).json()["files"]
    assert client.get(second, headers=headers).json()["files"] == []

    url = f"{first}/comments/{comment['id']}"
    assert client.delete(url, headers=headers).json()["comments"] == []
    assert client.delete(url, headers=headers).status_code == 404


def test_a_slice_is_deleted_for_good(client, db, make_user, gh_catalog, ready):
    headers = auth(_owner(db, gh_catalog))
    body = {
        "file_kind": "project",
        "file_id": str(ready.id),
        "family": "snapmaker-orca",
        "machine": "system:Snapmaker U1 (0.4 nozzle)",
        "process": "system:0.20 Standard @Snapmaker U1 (0.4 nozzle)",
        "filaments": ["system:Generic PLA"],
    }
    ids = []
    for process in ("0.20 Standard", "0.16 High Quality"):
        body["process"] = f"system:{process} @Snapmaker U1 (0.4 nozzle)"
        ids.append(
            client.post("/api/v1/slices", headers=headers, json=body).json()["id"]
        )
    wrong, good = (f"/api/v1/slices/{i}" for i in ids)
    busy = client.delete(wrong, headers=headers)
    assert (busy.status_code, busy.json()["error"]["code"]) == (409, "SLICE_RUNNING")
    for i in ids:
        service.execute(db, uuid.UUID(i))
    client.post(f"{wrong}/prints", headers=headers)
    client.post(f"{wrong}/comments", headers=headers, json={"body": "warped"})

    def keys(i: str) -> dict[str, str]:
        rows = select(SliceJobFile).where(SliceJobFile.job_id == uuid.UUID(i))
        return {f.name: f.storage_key for f in db.scalars(rows)}

    gone, kept = keys(ids[0]), keys(ids[1])
    assert gone["plate_1.gcode"] == kept["plate_1.gcode"]  # the same content
    assert gone["J.gcode.3mf"] != kept["J.gcode.3mf"]

    assert client.delete(wrong, headers=auth(make_user("eve"))).status_code == 404
    assert client.delete(wrong, headers=headers).status_code == 204
    assert client.get(wrong, headers=headers).status_code == 404
    assert client.delete(wrong, headers=headers).status_code == 404
    assert not storage.exists(gone["J.gcode.3mf"])
    assert storage.exists(kept["plate_1.gcode"])  # the other slice still has it
    assert client.get(good, headers=headers).json()["files"]
    # The same slice asked for again is made again, not found in the cache.
    body["process"] = "system:0.20 Standard @Snapmaker U1 (0.4 nozzle)"
    again = client.post("/api/v1/slices", headers=headers, json=body).json()
    assert again["status"] == "queued"


def test_included_pieces_are_part_of_a_preset(db, tmp_path, monkeypatch):
    """Bambu Studio keeps a printer's start G-code in a file of its own."""
    monkeypatch.setattr(presets, "version_root", lambda _folder: tmp_path)
    parent = {"type": "machine", "name": "base", "machine_start_gcode": "G28"}
    piece = {"name": "P1S start", "machine_start_gcode": "M620 S0A", "a": "piece"}
    printer = {
        "type": "machine",
        "name": "P1S",
        "instantiation": "true",
        "inherits": "base",
        "include": ["P1S start"],
        "a": "own",
    }
    for data in (parent, piece, printer):
        _json(tmp_path, f"BBL/machine/{data['name']}.json", data)
    _json(
        tmp_path,
        "BBL/machine/broken.json",
        printer | {"name": "broken", "include": ["gone"]},
    )
    presets.build_index(tmp_path)
    presets._index.cache_clear()  # noqa: SLF001
    ctx = presets.Context(db, None, "bambu-studio", "bs")
    got = presets.resolve(ctx, "machine", "system:P1S").settings
    assert got["machine_start_gcode"] == "M620 S0A"  # over the parent's
    assert got["a"] == "own"  # under the preset's
    assert got["name"] == "P1S"
    assert "include" not in got
    with pytest.raises(presets.PresetError, match="gone"):
        presets.resolve(ctx, "machine", "system:broken")
    presets._index.cache_clear()  # noqa: SLF001


def test_bambu_studio_plates_are_read_too(tmp_path):
    path = tmp_path / "b.gcode.3mf"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "Metadata/slice_info.config",
            '<config><plate><metadata key="index" value="1"/>'
            '<metadata key="prediction" value="4441"/>'
            '<metadata key="weight" value=""/>'
            '<filament id="1" type="PLA" color="#E8AFCF" used_m="14" used_g="41.75"/>'
            "</plate></config>",
        )
        z.writestr(
            "Metadata/plate_1.gcode",
            "; model printing time: 1h 13m 41s; total estimated time: 1h 14m 1s\n"
            "; total layer number: 242\n; curr_bed_type = Textured PEI Plate\n"
            "M190 S55 ; wait\nM190 S50\n",
        )
    with path.open("rb") as handle:
        (plate,) = slice_plates.read(handle)
    assert plate["grams"] == 41.75  # its weight was left empty
    assert plate["prepare_seconds"] == 20
    assert plate["layers"] == 242
    assert (plate["bed_type"], plate["bed_temperature"]) == ("Textured PEI Plate", 55)


def _slice(client, db, headers, ready, **extra):
    body = {
        "file_kind": "project",
        "file_id": str(ready.id),
        "family": "snapmaker-orca",
        "machine": "system:Snapmaker U1 (0.4 nozzle)",
        "process": "system:0.20 Standard @Snapmaker U1 (0.4 nozzle)",
        "filaments": ["system:Generic PLA"],
    } | extra
    made = client.post("/api/v1/slices", headers=headers, json=body)
    if made.status_code != 202:
        return made.json()
    service.execute(db, uuid.UUID(made.json()["id"]))
    return client.get(f"/api/v1/slices/{made.json()['id']}", headers=headers).json()


def test_a_slice_is_saved_into_its_project(client, db, gh_catalog, ready):
    headers = auth(_owner(db, gh_catalog))
    first = _slice(client, db, headers, ready)
    assert first["saved_as"] is None
    url = f"/api/v1/slices/{first['id']}/save"
    saved = client.post(url, headers=headers, json={}).json()
    assert saved["saved_as"] == "out/J.gcode.3mf"
    assert client.post(url, headers=headers, json={}).status_code == 200  # again

    def stored() -> list[ProjectFile]:
        return list(
            db.scalars(
                select(ProjectFile).where(
                    ProjectFile.project_id == ready.project_id,
                    ProjectFile.rel_path == "out/J.gcode.3mf",
                    ProjectFile.active,
                )
            )
        )

    (file,) = stored()
    assert file.is_output

    other = _slice(
        client,
        db,
        headers,
        ready,
        process="system:0.16 High Quality @Snapmaker U1 (0.4 nozzle)",
    )
    url = f"/api/v1/slices/{other['id']}/save"
    clash = client.post(url, headers=headers, json={})
    assert (clash.status_code, clash.json()["error"]["code"]) == (
        409,
        "SLICE_SAVE_EXISTS",
    )
    assert client.post(url, headers=headers, json={"replace": True}).json()["saved_as"]
    (file,) = stored()

    # Deleting the slice leaves what was saved.
    client.delete(f"/api/v1/slices/{other['id']}", headers=headers)
    assert storage.exists(file.storage_key)


def test_a_spool_prices_and_colours_its_slot(client, db, gh_catalog, ready):
    headers = auth(_owner(db, gh_catalog))
    f = Filament(
        catalog_id=gh_catalog.id,
        key="silk",
        name="Silk PLA",
        material="PLA",
        price_per_kg=Decimal(1000),
        colors=[{"name": "Gold", "hex": "#d4af37"}, {"name": "Odd", "hex": "gold"}],
    )
    db.add(f)
    db.commit()
    spools = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/slicing/spools", headers=headers
    ).json()
    assert [(s["color"], s["hex"]) for s in spools] == [
        ("Gold", "#D4AF37"),
        ("Odd", None),
    ]
    gold = {"filament_id": str(f.id), "color": "Gold"}
    two = ["system:Generic PLA"] * 2
    done = _slice(client, db, headers, ready, filaments=two, spools=[gold, None])
    assert done["presets"]["filaments"][0]["spool"]["name"] == "Silk PLA"
    assert "spool" not in done["presets"]["filaments"][1]
    assert done["cost"]["filament"] == "2.08"  # 2.08 g at 1000 a kilogram
    out = next(x for x in done["files"] if x["name"].endswith(".gcode.3mf"))
    link = client.post(f"/api/v1/slice-files/{out['id']}/link", headers=headers).json()
    with zipfile.ZipFile(io.BytesIO(client.get("/api/v1" + link["url"]).content)) as z:
        seen = json.loads(z.read("Metadata/piezario-seen.json"))
    args = seen["args"]
    assert args[args.index("--filament-colour") + 1].startswith("#D4AF37;")
    assert seen["seen"]["process.json"]["curr_bed_type"] == "Textured PEI Plate"

    unknown = {"filament_id": str(uuid.uuid4())}
    refused = _slice(client, db, headers, ready, spools=[unknown])
    assert refused["error"]["code"] == "SLICE_SPOOL_UNKNOWN"


def test_the_readme_names_a_preset(client, db, gh_catalog, ready):
    project = db.get(Project, ready.project_id)
    # An en dash, as a phone or a word processor types it.
    project.profiles = ["0.16 high quality @Snapmaker U1 (0.4 nozzle) \u2013 Keycaps"]
    db.commit()
    got = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/slicing/presets",
        headers=auth(_owner(db, gh_catalog)),
        params={
            "family": "snapmaker-orca",
            "machine": "system:Snapmaker U1 (0.4 nozzle)",
            "project": str(project.id),
        },
    ).json()
    keycaps = next(p for p in got["processes"] if p["name"].endswith("- Keycaps"))
    assert got["readme_process"] == keycaps["ref"]
    assert got["readme_filament"] is None


def test_the_tower_is_moved_until_it_fits(client, db, gh_catalog, ready):
    v = service.active_version(db, "snapmaker-orca")
    assert v is not None
    name = "0.20 Standard @Snapmaker U1 (0.4 nozzle)"
    process = (
        presets.version_root(v.folder)
        / presets.PROFILES
        / f"Snapmaker/process/{name}.json"
    )
    data = json.loads(process.read_text()) | {"enable_prime_tower": "1"}
    process.write_text(json.dumps(data | {"tower_fits": ["210"]}))  # the far edge
    headers = auth(_owner(db, gh_catalog))
    two = ["system:Generic PLA"] * 2
    assert _slice(client, db, headers, ready, filaments=two)["status"] == "done"
    # One filament has no tower to move, so the error stands.
    alone = _slice(client, db, headers, ready)
    assert alone["status"] == "failed"
    assert "outside of the printable area" in alone["error"]


def test_a_newer_project_is_relabelled(tmp_path):
    def label(version: str, reads: str | None, *, renew: bool = False) -> bytes:
        path = tmp_path / "part.3mf"
        with zipfile.ZipFile(path, "w") as z:
            model = GENERATED_MODEL.replace("1.0.0.0", version)
            z.writestr("3D/3dmodel.model", model + "<mesh/>" * 2000)
            z.writestr(
                "Metadata/project_settings.config",
                json.dumps({"wipe_tower_x": ["15"], "wipe_tower_y": ["116"]}),
            )
        prepare.prepare(path, [{"name": n} for n in "mpf"], reads, renew=renew)
        assert prepare.tower_spots(path, (270, 270))[0] == ("15", "116")
        with zipfile.ZipFile(path) as z:
            return z.read("3D/3dmodel.model")

    assert b"BambuStudio-01.10.01.50<" in label("02.07.01.62", "01.10.01.50")
    assert b"BambuStudio-01.04.02.13<" in label("01.04.02.13", "01.10.01.50")
    # An old number would have the slicer put settings back as they were.
    assert b"BambuStudio-02.09.02.65<" in label("2.3.5", "02.09.02.65", renew=True)
    assert label("02.07.01.62", None).count(b"<mesh/>") == 2000  # all of it copied


def test_filaments_with_variants_are_indexed():
    both = {"filament_extruder_variant": ["Standard", "High Flow"], "t": ["1", "2"]}
    one = {"filament_extruder_variant": ["Standard"], "t": ["3"]}
    files = [{"name": "m"}, {"name": "p"}, both | {"name": "a"}, one | {"name": "b"}]
    out = prepare.project_settings(files)
    assert out["t"] == ["1", "2", "3"]
    assert out["filament_self_index"] == ["1", "1", "2"]
    assert "filament_self_index" not in prepare.project_settings(
        [{"name": "m"}, {"name": "p"}, {"name": "a", "t": ["1"]}]
    )


def _built(path: Path, items: str, extra: str = "") -> bytes:
    """A 3MF whose part spans z -2 to 2, sliced settings added."""
    mesh = (
        '<mesh><vertices><vertex x="0" y="0" z="-2"/><vertex x="1" y="0" z="2"/>'
        '<vertex x="0" y="30" z="0"/></vertices></mesh>'
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "3D/3dmodel.model",
            GENERATED_MODEL.replace("</model>", "")
            + f'<resources><object id="1" type="model">{mesh}</object>'
            f'<object id="2" type="model">{mesh}</object>'
            '<object id="3" type="model"><components><component objectid="1"/>'
            '<component objectid="2" transform="1 0 0 0 1 0 0 0 1 0 0 -40"/>'
            f"</components></object></resources><build>{items}</build></model>",
        )
        z.writestr(
            "Metadata/model_settings.config", f"<config>{extra}<plate/></config>"
        )
        z.writestr("Metadata/project_settings.config", "{}")
    assert prepare.prepare(path, [{"name": n} for n in "mpf"])
    with zipfile.ZipFile(path) as z:
        return z.read("3D/3dmodel.model")


def test_a_sunken_part_is_stood_on_the_bed(tmp_path):
    at = "1 0 0 0 1 0 0 0 1 128 128"
    path = tmp_path / "part.3mf"
    out = _built(path, f'<item objectid="1" transform="{at} 0" printable="1"/>')
    assert f'transform="{at} 2" printable="1"'.encode() in out
    assert b'transform="1 0 0 0 1 0 0 0 1 0 0 2"' in _built(
        path, '<item objectid="1"/>'
    )
    # One that stands on it, or above, is where it should be.
    assert f'transform="{at} 2"'.encode() in _built(
        path, f'<item objectid="1" transform="{at} 2"/>'
    )
    # Laid on its side, it is its width that counts.
    side = "1 0 0 0 0 -1 0 1 0 0 0 0"
    assert b"0 0 30" in _built(path, f'<item objectid="1" transform="{side}"/>')
    # What it is made of counts, but not a modifier hanging below.
    both = f'<item objectid="3" transform="{at} 0"/>'
    assert f"{at} 42".encode() in _built(path, both)
    modifier = '<part id="2" subtype="modifier_part"></part>'
    assert f"{at} 2".encode() in _built(path, both, modifier)


def test_a_large_model_is_read_a_piece_at_a_time(tmp_path, monkeypatch):
    """The worker has less memory than some models take."""
    monkeypatch.setattr(onbed, "PIECE", 64 * 1024)
    path = tmp_path / "part.3mf"
    vertex = '<vertex x="1.234567" y="2.345678" z="{:.6f}"/>'
    mesh = "".join(vertex.format(n % 700 / 100 - 3) for n in range(200_000))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "3D/3dmodel.model",
            '<model><resources><object id="1"><mesh><vertices>'
            f"{mesh}</vertices></mesh></object></resources>"
            '<build><item objectid="1"/><item objectid="1" '
            'transform="1 0 0 0 0 1 0 -1 0 0 0 9"/></build></model>',
        )
        z.writestr("Metadata/project_settings.config", "{}")
    size = len(mesh)
    del mesh
    tracemalloc.start()
    try:
        assert prepare.prepare(path, [{"name": n} for n in "mpf"])
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < size / 4
    with zipfile.ZipFile(path) as z:
        out = z.read("3D/3dmodel.model")
    assert out.count(b"<vertex ") == 200_000
    # Upright it reaches 3 mm under the bed; on its side, and higher, it
    # does not.
    assert b'<item transform="1 0 0 0 1 0 0 0 1 0 0 3" objectid="1"/>' in out
    assert b'transform="1 0 0 0 0 1 0 -1 0 0 0 9"/>' in out


def test_a_slice_cut_short_is_run_again_once(client, db, engine, gh_catalog, ready):
    headers = auth(_owner(db, gh_catalog))
    body = {
        "file_kind": "project",
        "file_id": str(ready.id),
        "family": "snapmaker-orca",
        "machine": "system:Snapmaker U1 (0.4 nozzle)",
        "process": "system:0.20 Standard @Snapmaker U1 (0.4 nozzle)",
        "filaments": ["system:Generic PLA"],
    }
    made = client.post("/api/v1/slices", headers=headers, json=body).json()
    url = f"/api/v1/slices/{made['id']}"
    job = next(
        j
        for j in db.scalars(select(Job).where(Job.kind == jobs.RUN_SLICE))
        if j.payload["slice_id"] == made["id"]
    )

    def cut_short() -> None:
        """As a worker leaves it that is killed half-way."""
        job.status, job.attempts = JobStatus.RUNNING, job.attempts + 1
        job.started_at = utcnow() - dt.timedelta(minutes=2)
        row = db.get(SliceJob, uuid.UUID(made["id"]))
        row.status, row.stage = JobStatus.RUNNING, "preparing"
        db.commit()

    cut_short()
    with engine.connect() as busy:  # another worker is still at it
        lock = jobs._lock(job.id)  # noqa: SLF001
        busy.execute(select(func.pg_advisory_lock(lock)))
        worker.recover(db)
        assert job.status is JobStatus.RUNNING
        busy.execute(select(func.pg_advisory_unlock(lock)))
    worker.recover(db)
    assert job.status is JobStatus.QUEUED
    assert client.get(url, headers=headers).json()["error"] is None

    # Cut short again, it is neither left turning nor tried for ever.
    cut_short()
    worker.recover(db)
    assert job.status is JobStatus.FAILED
    shown = client.get(url, headers=headers).json()
    assert shown["status"] == "failed"
    assert "cut short" in shown["error"]


def test_a_project_is_priced_by_its_dearest_unsaved_slice(
    client, db, gh_catalog, ready
):
    headers = auth(_owner(db, gh_catalog))
    db.add(CostSettings(catalog_id=gh_catalog.id, filament_per_kg=Decimal(100)))
    db.commit()
    url = f"/api/v1/projects/{ready.project_id}/cost"

    def card() -> dict | None:
        r = client.get(url, headers=headers)
        return r.json() if r.content else None

    small = _slice(client, db, headers, ready)
    large = _slice(
        client,
        db,
        headers,
        ready,
        process="system:0.16 High Quality @Snapmaker U1 (0.4 nozzle)",
    )
    row = db.get(SliceJob, uuid.UUID(large["id"]))
    row.summary = row.summary | {"grams": 50, "filaments": []}
    db.commit()
    seen = card()
    assert seen is not None
    assert seen["unsaved"] == {
        "slice_id": large["id"],
        "name": "J.3mf",
        "file_kind": "project",
        "file_id": str(ready.id),
    }
    assert "NO_SLICED_OUTPUT" not in seen["notes"]
    guess = Decimal(seen["groups"][0]["rows"]["filament"])
    assert guess == Decimal("6.5")  # 50 g at 100 a kilo, and the risk

    # Saved, it is the project's own at once, though it is the cheaper one.
    client.post(f"/api/v1/slices/{small['id']}/save", headers=headers, json={})
    seen = card()
    assert seen is not None
    assert seen["unsaved"] is None
    assert Decimal(seen["groups"][0]["rows"]["filament"]) < guess
    assert seen["groups"][0]["files"][0]["rel_path"] == "out/J.gcode.3mf"


def test_a_project_is_priced_by_the_filaments_of_its_slice(
    client, db, gh_catalog, ready
):
    headers = auth(_owner(db, gh_catalog))
    project = db.get(Project, ready.project_id)
    project.materials, project.failure_risk = [], None
    db.add(CostSettings(catalog_id=gh_catalog.id, filament_per_kg=Decimal(100)))
    made = {
        key: Filament(
            catalog_id=gh_catalog.id,
            key=key,
            name=key,
            material=material,
            price_per_kg=Decimal(price),
            colors=[],
        )
        for key, material, price in [
            ("a-petg", "PETG", 40),
            ("b-pla", "PLA", 10),
            ("c-silk", "PLA", 30),
        ]
    }
    db.add_all(made.values())
    db.commit()

    def card(**params) -> dict:
        url = f"/api/v1/projects/{ready.project_id}/cost"
        return client.get(url, headers=headers, params=params).json()

    def rates(seen: dict) -> list[int]:
        slots = seen["groups"][0]["files"][0]["materials"]
        return sorted(int(Decimal(m["rate"])) for m in slots)

    silk = {"filament_id": str(made["c-silk"].id)}
    three = ["system:Generic PLA"] * 3
    done = _slice(client, db, headers, ready, filaments=three, spools=[silk])
    row = db.get(SliceJob, uuid.UUID(done["id"]))
    row.summary = row.summary | {
        "filaments": [
            {"slot": 1, "type": "PLA", "grams": 50},
            {"slot": 2, "type": "PETG", "grams": 5},
            {"slot": 3, "type": "PLA", "grams": 5},
            {"slot": 4, "type": "ABS", "grams": 5},
        ]
    }
    db.commit()
    seen = card()
    # Its spool; the first of its own material; no filament, the default.
    assert rates(seen) == [10, 30, 40, 100]
    assert seen["filament_key"] == "c-silk"  # prices the most of it
    assert [f["key"] for f in seen["filament_options"]] == ["a-petg", "b-pla", "c-silk"]
    # One picked on the card is for its own material only.
    assert rates(card(filament_key="b-pla")) == [10, 10, 40, 100]
    assert rates(card(filament_key="-")) == [100, 100, 100, 100]

    # A project that declares its materials keeps its one filament, but
    # for the slots that were given another.
    project.materials = ["PLA"]
    db.commit()
    assert rates(card()) == [10, 10, 10, 30]
    assert rates(card(filament_key="b-pla")) == [10, 10, 10, 10]


def test_a_saved_slice_keeps_its_filaments(client, db, gh_catalog, ready):
    headers = auth(_owner(db, gh_catalog))
    project = db.get(Project, ready.project_id)
    project.materials = []
    silk = Filament(
        catalog_id=gh_catalog.id,
        key="silk",
        name="Silk",
        material="PLA",
        price_per_kg=Decimal(30),
        colors=[],
    )
    cheap = Filament(
        catalog_id=gh_catalog.id,
        key="cheap",
        name="Cheap",
        material="PLA",
        price_per_kg=Decimal(10),
        colors=[],
    )
    db.add_all([silk, cheap])
    db.commit()
    done = _slice(client, db, headers, ready, spools=[{"filament_id": str(silk.id)}])
    client.post(f"/api/v1/slices/{done['id']}/save", headers=headers, json={})
    client.delete(f"/api/v1/slices/{done['id']}", headers=headers)
    seen = client.get(
        f"/api/v1/projects/{ready.project_id}/cost", headers=headers
    ).json()
    assert seen["unsaved"] is None
    assert seen["filament_key"] == "silk"
    (slot,) = seen["groups"][0]["files"][0]["materials"]
    assert Decimal(slot["rate"]) == 30


@pytest.mark.parametrize(
    ("objects", "extra", "used"),
    [
        # An object with no filament of its own prints with the first.
        ('<object id="1"><part id="1"/></object>', {}, [1]),
        # Its parts' come before its own, which the others take.
        (
            '<object id="1"><metadata key="extruder" value="2"/><part id="1">'
            '<metadata key="extruder" value="3"/></part><part id="2"></part></object>',
            {},
            [2, 3],
        ),
        # Changed by layer height, as a download may be coloured.
        (
            '<object id="1"></object>',
            {
                "Metadata/custom_gcode_per_layer.xml": '<layer top_z="40.2" type="2" '
                'extruder="2" color="#C8C8C8"/>'
            },
            [1, 2],
        ),
        # Painted: with which is not read, so none is taken for free.
        (
            '<object id="1"></object>',
            {"3D/Objects/a.model": '<triangle v1="0" v2="1" v3="2" paint_color="8"/>'},
            [1, 2, 3],
        ),
    ],
)
def test_which_filaments_the_part_itself_uses(objects, extra, used):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
        z.writestr(
            "Metadata/project_settings.config",
            json.dumps({"filament_colour": ["#FFFFFF", "#000000", "#FF0000"]}),
        )
        z.writestr("Metadata/model_settings.config", f"<config>{objects}</config>")
        for name, text in extra.items():
            z.writestr(name, text)
    out.seek(0)
    slots = inspect3mf.inspect(out).slots
    assert [s.slot for s in slots if s.used] == used
