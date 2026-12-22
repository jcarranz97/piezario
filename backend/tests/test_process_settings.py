"""Changing a process's settings in the Lab (FR-321)."""

import io
import json
import uuid
import zipfile

import pytest

from app.slicing import inspect3mf, presets, process_settings as ps, service
from tests.conftest import auth, write
from tests.test_slicing import (  # noqa: F401 — two of them are fixtures
    _owner,
    fake_install,
    profiles,
    ready,
)
from tests.test_sync import do_sync

FAMILY = "snapmaker-orca"
KEYCAPS = "0.16 High Quality @Snapmaker U1 (0.4 nozzle) - Keycaps"


@pytest.fixture
def lab(client, db, gh_catalog, ready):  # noqa: F811
    """Slices the catalog's file, and tells what the slicer was given."""
    headers = auth(_owner(db, gh_catalog))
    file = {"kind": "project", "file_id": str(ready.id)}
    source = client.get("/api/v1/lab/source", headers=headers, params=file).json()
    preset = {k: source[k] for k in ("machine", "process")} | {"family": FAMILY}

    class Lab:
        project_id = source["file"]["project_id"]

        def settings(self) -> dict:
            r = client.get(
                f"/api/v1/catalogs/{gh_catalog.id}/slicing/process-settings",
                headers=headers,
                params=preset | file,
            )
            assert r.status_code == 200, r.text
            return r.json()

        def start(self, **changes: str):
            body = preset | {
                "file_kind": "project",
                "file_id": str(ready.id),
                "filaments": source["filaments"],
                "changes": changes,
            }
            return client.post("/api/v1/slices", headers=headers, json=body)

        def slice(self, **changes: str) -> dict:
            started = self.start(**changes)
            assert started.status_code == 202, started.text
            service.execute(db, uuid.UUID(started.json()["id"]))
            job = started.json()["id"]
            return client.get(f"/api/v1/slices/{job}", headers=headers).json()

        def given(self, job: dict) -> dict:
            out = next(f for f in job["files"] if f["name"].endswith(".gcode.3mf"))
            link = client.post(
                f"/api/v1/slice-files/{out['id']}/link", headers=headers
            ).json()["url"]
            got = client.get("/api/v1" + link).content
            with zipfile.ZipFile(io.BytesIO(got)) as z:
                return json.loads(z.read("Metadata/piezario-seen.json"))

        def keep(self, changes: dict | None) -> int:
            return client.put(
                f"/api/v1/projects/{self.project_id}/slicing/default",
                headers=headers,
                params={"family": FAMILY},
                json={"changes": changes},
            ).status_code

    return Lab()


def test_nothing_that_holds_gcode_or_runs_programs_can_be_changed():
    for key in ps.SETTINGS:
        assert "gcode" not in key
        assert "script" not in key
    for key in ("post_process", "machine_start_gcode", "filename_format", "notes"):
        assert key not in ps.SETTINGS
        with pytest.raises(ps.SettingError):
            ps.clean(key, "x")


@pytest.mark.parametrize(
    ("key", "given", "kept"),
    [
        ("brim_width", "5.0", "5"),
        ("brim_width", "101", None),
        ("brim_width", "5%", None),
        ("brim_width", "nan", None),
        ("brim_width", "5\nM104 S999", None),
        ("brim_type", "outer_only", "outer_only"),
        ("brim_type", "painted", None),
        ("wall_loops", "3", "3"),
        ("wall_loops", "2.5", None),
        ("sparse_infill_density", "20", "20%"),
        ("sparse_infill_density", "120%", None),
        ("outer_wall_line_width", "105%", "105%"),
        ("outer_wall_line_width", "3", None),
        ("enable_support", "1", "1"),
        ("enable_support", "yes", None),
        ("raft_first_layer_expansion", "-1", "-1"),
    ],
)
def test_a_value_is_checked(key, given, kept):
    if kept is None:
        with pytest.raises(ps.SettingError):
            ps.clean(key, given)
    else:
        assert ps.clean(key, given) == kept


def test_a_choice_is_put_in_the_slicers_own_words():
    pattern = "top_surface_pattern"
    assert ps.fit("bambu-studio", pattern, "rectilinear") == "zig-zag"
    assert ps.fit(FAMILY, pattern, "zig-zag") == "rectilinear"
    assert ps.fit("bambu-studio", "sparse_infill_pattern", "tpmsd") is None
    with pytest.raises(ps.SettingError):
        ps.clean_all("bambu-studio", {"sparse_infill_pattern": "tpmsd"})
    # No setting offers the same choice twice in one slicer.
    for family in ("bambu-studio", FAMILY):
        for s in ps.SETTINGS.values():
            names = [name for _, name in ps.choices(family, s)]
            assert len(names) == len(set(names)), s.key


def test_a_change_reaches_the_slicer(lab):
    plain = lab.slice()
    job = lab.slice(brim_type="outer_only", brim_width="8", wall_loops="4")
    assert job["status"] == "done", job["error"]
    assert job["id"] != plain["id"]
    assert [(c["label"], c["value"], c["used"]) for c in job["changes"]] == [
        ("Brim type", "Outer brim only", None),
        ("Brim width", "8 mm", None),
        ("Wall loops", "4", None),
    ]
    seen = lab.given(job)
    for given in (seen["seen"]["process.json"], seen["project"]):
        assert (given["brim_type"], given["wall_loops"]) == ("outer_only", "4")
        assert given["sparse_infill_density"] == "100%"  # the preset's still
    # Said in the project, as the slicers themselves do.
    marked = seen["project"]["different_settings_to_system"]
    assert marked == ["brim_type;brim_width;wall_loops", "", ""]
    # In any order it is the same slice, and not the one without them.
    again = lab.start(wall_loops="4", brim_width="8.0", brim_type="outer_only").json()
    assert again["id"] == job["id"]
    assert lab.start().json()["id"] == plain["id"]
    assert "different_settings_to_system" not in lab.given(plain)["project"]


def test_a_setting_kept_per_extruder_stays_so():
    process = {"outer_wall_speed": ["200", "500"], "wall_loops": "2"}
    assert ps.apply(process, {"outer_wall_speed": "90", "wall_loops": "3"}) == {
        "outer_wall_speed": ["90", "90"],
        "wall_loops": "3",
    }
    assert process["outer_wall_speed"] == ["200", "500"]


def test_what_the_slicer_did_not_take_is_told(lab):
    job = lab.slice(seam_position="random")
    (change,) = job["changes"]
    assert (change["value"], change["used"]) == ("Random", "Aligned")
    job = lab.slice(brim_width="99")
    assert job["status"] == "failed"
    assert job["error"] == ("The slicer refused the settings. Brim width: too wide 99")
    assert lab.start(post_process="/bin/sh").status_code == 422
    assert lab.start(brim_width="-1").json()["error"]["code"] == "SLICE_SETTING_INVALID"


def test_a_change_can_need_another_filament(lab):
    refused = lab.start(enable_support="1", support_interface_filament="2")
    assert refused.json()["error"]["code"] == "SLICE_FILAMENT_MISSING"


def test_the_settings_are_the_presets_and_the_slicers(client, db, lab):
    del client
    v = service.active_version(db, FAMILY)
    assert v is not None
    shown = {s["key"]: s for s in lab.settings()["settings"]}
    assert shown["sparse_infill_density"]["value"] == "100%"  # the preset's
    assert shown["brim_type"]["value"] == "auto_brim"  # the slicer's own
    assert shown["outer_wall_speed"]["value"] == "200"
    assert "wall_transition_angle" not in shown  # this slicer has no such thing
    # Learnt from the test slice, and not from one with changes.
    lab.slice(brim_type="no_brim")
    kept = ps.defaults(presets.version_root(v.folder))
    assert kept is not None
    assert kept["brim_type"] == "auto_brim"


def _saved_with(profiles, **settings) -> None:  # noqa: F811
    """The catalog's file, saved again with settings of its own."""
    path = profiles / "models/keycaps/j/J.3mf"
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    name = "Metadata/project_settings.config"
    data = json.loads(parts[name]) | settings
    data["different_settings_to_system"] = [";".join(settings), "", ""]
    parts[name] = json.dumps(data).encode()
    with zipfile.ZipFile(path, "w") as z:
        for n, body in parts.items():
            z.writestr(n, body)
    write(profiles, "models/keycaps/j/note.txt", "saved again")


def test_the_files_own_changes_come_first(db, gh_catalog, profiles, lab):  # noqa: F811
    assert lab.settings()["own"] == {}
    _saved_with(
        profiles,
        brim_type="outer_only",
        outer_wall_speed=["60", "60"],
        seam_position="painted_by_hand",
        machine_start_gcode="G28",
    )
    do_sync(db, gh_catalog, profiles)
    assert lab.keep({"brim_type": "no_brim", "wall_loops": "5"}) == 204
    seen = lab.settings()
    # Both are given; the Lab puts the file's over the project's.
    assert seen["own"] == {"brim_type": "outer_only", "outer_wall_speed": "60"}
    # Nor has this slicer wall loops, as far as its test slice told.
    assert seen["project"] == {"brim_type": "no_brim"}
    assert sorted(seen["left_out"]) == ["Seam position", "machine_start_gcode"]


def test_a_project_keeps_changes(lab):
    assert lab.keep({"brim_width": "500"}) == 422
    assert lab.keep({"brim_type": "outer_only"}) == 204
    assert lab.settings()["project"] == {"brim_type": "outer_only"}
    assert lab.keep(None) == 204  # not said, so as it was
    assert lab.settings()["project"] == {"brim_type": "outer_only"}
    assert lab.keep({}) == 204
    assert lab.settings()["project"] == {}


def test_a_bare_file_has_no_changes():
    assert inspect3mf.inspect(io.BytesIO(b"not a zip")).changes == {}
