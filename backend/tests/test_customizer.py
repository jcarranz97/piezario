"""Introspection and the sandbox runner (FR-272, FR-274, FR-275, NFR-011)."""

import datetime as dt
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app import storage
from app.audit_log.models import ActionChannel
from app.catalogs.models import CatalogMember
from app.config import settings
from app.customizer import introspect, rundir, runs
from app.customizer.models import CustomizerRunFile
from app.customizer.runner import Command, KubernetesRunner
from app.jobs.models import JobStatus
from app.slicing.models import SliceJob, SlicePrint, SlicerStatus, SlicerVersion
from app.users.models import User
from tests.conftest import auth, write
from tests.test_assets import TTF, put
from tests.test_sync import do_sync, live

GENERATOR = """\
import pathlib
import click

print("importing makes noise")
SOURCE = pathlib.Path(__file__).parent.parent / "blank" / "blank.stl"
DEPENDENT_DEFAULTS = {"--depth": {"on": "--style", "map": {"cut": 0.6}}}

@click.command()
@click.option("--name-text", default="", help="Name on the part.")
@click.option("--style", type=click.Choice(["part", "cut"]), default="part")
@click.option("--depth", type=float, default=0.8)
@click.option("--word", multiple=True)
def main(name_text, style, depth, word):
    assert SOURCE.exists(), "the declared input was not placed"
    print(name_text)
"""


@pytest.fixture
def custom(repo: Path) -> Path:
    write(repo, "models/names/blank/blank.stl", "solid blank")
    write(
        repo,
        "models/names/tag/README.md",
        "---\ncustomize:\n  script: tag.py\n  inputs: [../blank/blank.stl]\n---\n",
    )
    write(repo, "models/names/tag/tag.py", GENERATOR)
    write(
        repo,
        "models/names/broken/README.md",
        "---\ncustomize:\n  script: broken.py\n  inputs: [../../../etc/passwd]\n---\n",
    )
    write(repo, "models/names/broken/broken.py", "raise SystemExit('nope')\n")
    return repo


def test_a_generators_form_is_read_in_the_sandbox(db, gh_catalog, custom):
    do_sync(db, gh_catalog, custom)
    assert {p.path for p in introspect.pending(db)} == {"names/tag", "names/broken"}
    assert introspect.queue_if_pending(db)
    assert not introspect.queue_if_pending(db)  # one job at a time

    assert introspect.run_batch(db) == 2
    projects = live(db, gh_catalog)
    tag = projects["names/tag"]
    assert tag.customize_error is None
    schema = tag.customize_schema
    assert schema is not None
    params = {p["opt"]: p for p in schema["params"]}
    assert params["--style"]["choices"] == ["part", "cut"]
    assert params["--word"]["multiple"]
    assert schema["dependent_defaults"]["--depth"]["on"] == "--style"

    broken = projects["names/broken"]
    assert broken.customize_schema is None
    assert broken.customize_error is not None
    assert "nope" in broken.customize_error
    # Nothing is left behind, and nothing is due until something changes.
    assert not any(rundir.runs_root().iterdir())
    assert introspect.pending(db) == []


def test_a_changed_script_is_read_again(db, gh_catalog, custom):
    do_sync(db, gh_catalog, custom)
    introspect.run_batch(db)
    write(custom, "models/names/tag/tag.py", GENERATOR.replace("--depth", "--height"))
    do_sync(db, gh_catalog, custom)
    # The neighbour too: a sibling's script may be one it imports.
    assert [p.path for p in introspect.pending(db)] == ["names/broken", "names/tag"]
    introspect.run_batch(db)
    schema = live(db, gh_catalog)["names/tag"].customize_schema
    assert schema is not None
    assert "--height" in {p["opt"] for p in schema["params"]}


def test_inputs_outside_the_catalog_are_reported(db, gh_catalog, custom):
    do_sync(db, gh_catalog, custom)
    broken = live(db, gh_catalog)["names/broken"]
    placed, missing = rundir.resolve_inputs(db, broken)
    assert missing == ["../../../etc/passwd"]
    # Its siblings' scripts come along, and nothing else of theirs.
    assert [p.rel for p in placed] == ["models/names/tag/tag.py"]


def test_a_freecad_generator_gets_the_freecad_runtime(db, gh_catalog, custom):
    write(
        custom,
        "models/names/knot/README.md",
        "---\ncustomize:\n  script: knot_cli.py\n---\n",
    )
    write(custom, "models/names/knot/knot_cli.py", "import click\n")
    write(custom, "models/names/knot/knot.py", "import FreeCAD\nimport Part\n")
    write(
        custom,
        "models/names/pinned/README.md",
        "---\ncustomize:\n  script: p.py\n  runtime: cad-py312\n---\n",
    )
    write(custom, "models/names/pinned/p.py", "import FreeCAD\n")
    write(
        custom,
        "models/names/both/README.md",
        "---\ncustomize:\n  script: b.py\n---\n",
    )
    write(custom, "models/names/both/b.py", "import build123d\n# then freecadcmd\n")
    write(custom, "models/names/both/fc.py", "import FreeCAD\n")
    do_sync(db, gh_catalog, custom)
    projects = live(db, gh_catalog)
    assert introspect.runtime_of(db, projects["names/knot"]) == "freecad"
    assert introspect.runtime_of(db, projects["names/tag"]) == "cad-py312"
    assert introspect.runtime_of(db, projects["names/both"]) == "cad-py312"
    # What the README names wins.
    assert introspect.runtime_of(db, projects["names/pinned"]) == "cad-py312"


def test_parse_reads_only_the_marked_line():
    good = 'noise\nPIEZARIO-SCHEMA {"params": []}\n'
    assert introspect.parse(good) == {"params": []}
    assert "error" in introspect.parse("Traceback\nImportError: no OCP")


def test_the_sandbox_job_is_locked_down(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOMIZER_RUNTIMES", {"cad-py312": "img@sha"})
    monkeypatch.setattr(settings, "CUSTOMIZER_FILES_SUBPATH", "media")
    runner = KubernetesRunner.__new__(KubernetesRunner)
    job = runner._job(  # noqa: SLF001
        Command(
            run_id="abc",
            runtime="cad-py312",
            workdir="models/names/tag",
            script="tag.py",
            args=["--name-text", "Sofia"],
        )
    )
    pod = job["spec"]["template"]["spec"]
    container = pod["containers"][0]
    assert job["spec"]["backoffLimit"] == 0
    assert pod["automountServiceAccountToken"] is False
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    assert container["securityContext"]["capabilities"] == {"drop": ["ALL"]}
    assert container["args"] == ["python", "tag.py", "--name-text", "Sofia"]
    assert container["workingDir"] == "/run/models/names/tag"
    assert container["volumeMounts"][0]["subPath"] == "media/runs/abc"


# --- runs -------------------------------------------------------------------

MAKER = """\
import pathlib
import click

@click.command()
@click.option("--name-text", default="", help="Name on the part.")
@click.option("--style", type=click.Choice(["part", "cut"]), default="part")
@click.option("--depth", type=float, default=0.8)
@click.option("--font-path", type=click.Path(exists=True, dir_okay=False))
@click.option("--word", multiple=True)
@click.option("--step/--no-step", default=True)
@click.option("--outdir", default="out")
def main(name_text, style, depth, font_path, word, step, outdir):
    out = pathlib.Path(outdir)
    out.mkdir(exist_ok=True)
    font = pathlib.Path(font_path).name if font_path else "none"
    body = f"{name_text}|{style}|{depth}|{font}|{','.join(word)}|{step}"
    (out / "tag.3mf").write_text(body)


if __name__ == "__main__":
    main()
"""


@pytest.fixture
def maker(repo: Path) -> Path:
    write(
        repo,
        "models/names/maker/README.md",
        "---\ncustomize:\n  script: maker.py\n  defaults:\n    --depth: 1.5\n"
        "  basic:\n    - opt: --name-text\n      label: Name\n"
        "  from_catalog:\n    --font-path: fonts\n---\n",
    )
    write(repo, "models/names/maker/maker.py", MAKER)
    write(repo, "models/names/maker/out/old.3mf", "committed output")
    put(repo, "fonts/Lobster-Regular.ttf", TTF + b"lobster")
    return repo


def _ready(db, gh_catalog, maker):
    do_sync(db, gh_catalog, maker)
    introspect.run_batch(db)
    return live(db, gh_catalog)["names/maker"]


def _owner(db, catalog) -> dict[str, str]:
    owner_id = db.scalar(
        select(CatalogMember.user_id).where(CatalogMember.catalog_id == catalog.id)
    )
    return auth(db.get(User, owner_id))


def test_a_run_generates_caches_and_downloads(  # noqa: PLR0915 — a whole life
    client, db, make_user, gh_catalog, maker
):
    project = _ready(db, gh_catalog, maker)
    headers = _owner(db, gh_catalog)

    form = client.get(f"/api/v1/projects/{project.id}/customizer", headers=headers)
    assert form.status_code == 200, form.text
    body = form.json()
    assert body["available"]
    assert [p["label"] for p in body["basic"]] == ["Name"]
    fields = {p["name"]: p for g in body["advanced"] for p in g["params"]}
    assert "outdir" not in fields  # the runner's, never the form's
    assert fields["depth"]["default"] == 1.5
    font = fields["font_path"]["choices"][0]
    assert font["label"] == "Lobster"
    assert font["font_format"] == "truetype"

    bad = client.post(
        f"/api/v1/projects/{project.id}/customizer/runs",
        headers=headers,
        json={"params": {"style": "../../etc"}},
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "CUSTOMIZER_PARAM_INVALID"
    path = client.post(
        f"/api/v1/projects/{project.id}/customizer/runs",
        headers=headers,
        json={"params": {"font_path": "/etc/passwd"}},
    )
    assert path.status_code == 422

    params = {
        "name_text": "Sofia",
        "font_path": font["value"],
        "word": ["A", "", "B"],
        "step": False,
    }
    started = client.post(
        f"/api/v1/projects/{project.id}/customizer/runs",
        headers=headers,
        json={"params": params},
    )
    assert started.status_code == 202, started.text
    run = started.json()
    assert run["status"] == "queued"
    assert run["argv"][:4] == ["--name-text", "Sofia", "--depth", "1.5"]
    assert "--no-step" in run["argv"]
    assert run["argv"].count("--word") == 2

    runs.execute(db, uuid.UUID(run["id"]))
    done = client.get(f"/api/v1/customizer-runs/{run['id']}", headers=headers).json()
    assert done["status"] == "done", (done["error"], done["log_tail"])
    # Only what the run wrote: not the committed out/old.3mf.
    assert [f["rel_path"] for f in done["files"]] == ["out/tag.3mf"]

    link = client.post(
        f"/api/v1/customizer-files/{done['files'][0]['id']}/link", headers=headers
    ).json()
    got = client.get("/api/v1" + link["url"])
    assert got.status_code == 200
    assert got.text == "Sofia|part|1.5|Lobster-Regular.ttf|A,B|False"

    again = client.post(
        f"/api/v1/projects/{project.id}/customizer/runs",
        headers=headers,
        json={"params": params},
    )
    assert again.status_code == 200
    assert again.json()["cache_hit"]
    assert again.json()["id"] == run["id"]

    # A new run is measured against this project's earlier ones.
    other = client.post(
        f"/api/v1/projects/{project.id}/customizer/runs",
        headers=headers,
        json={"params": {**params, "name_text": "Ana"}},
    ).json()
    assert other["stage"] is None
    assert other["expected_seconds"] is not None
    runs.execute(db, uuid.UUID(other["id"]))

    history = client.get(
        f"/api/v1/projects/{project.id}/customizer/runs", headers=headers
    ).json()
    assert [r["id"] for r in history] == [other["id"], run["id"]]

    # Deleted for good, with the slices of it.
    doomed = client.post(
        f"/api/v1/projects/{project.id}/customizer/runs",
        headers=headers,
        json={"params": {**params, "name_text": "Test"}},
    ).json()
    url = f"/api/v1/customizer-runs/{doomed['id']}"
    assert client.delete(url, headers=headers).status_code == 409  # still queued
    runs.execute(db, uuid.UUID(doomed["id"]))
    made = db.scalar(
        select(CustomizerRunFile).where(
            CustomizerRunFile.run_id == uuid.UUID(doomed["id"])
        )
    )
    version = SlicerVersion(
        family="snapmaker-orca", version="1", status=SlicerStatus.INSTALLED
    )
    db.add(version)
    db.flush()
    job = SliceJob(
        catalog_id=project.catalog_id,
        project_id=project.id,
        run_file_id=made.id,
        input_name="tag.3mf",
        family="snapmaker-orca",
        slicer_version_id=version.id,
        presets={"process": {"ref": "x", "name": "x"}},
        channel=ActionChannel.WEB,
        cache_key="k",
        status=JobStatus.DONE,
    )
    db.add(job)
    db.flush()
    db.add(SlicePrint(job_id=job.id))
    db.commit()
    key, job_id = made.storage_key, job.id
    seen = client.get(url, headers=headers).json()
    assert (seen["slices"], seen["prints"]) == (1, 1)
    assert client.delete(url, headers=auth(make_user("eve"))).status_code == 404
    assert client.delete(url, headers=headers).status_code == 204
    assert client.get(url, headers=headers).status_code == 404
    db.expire_all()
    assert db.get(SliceJob, job_id) is None
    assert not storage.exists(key)

    # Thirty days without a download: the files go, the run stays. Not one
    # that was given a name.
    later = dt.datetime.now(dt.UTC) + dt.timedelta(days=31)
    kept = f"/api/v1/customizer-runs/{other['id']}"
    assert (
        client.patch(kept, headers=headers, json={"name": "Ana's"}).status_code == 200
    )
    assert client.get(kept, headers=headers).json()["name"] == "Ana's"
    client.patch(kept, headers=headers, json={"name": None})
    assert runs.expire(db, later) == 2
    gone = client.get(f"/api/v1/customizer-runs/{run['id']}", headers=headers).json()
    assert gone["expired"]
    assert gone["files"] == []
    assert client.get("/api/v1" + link["url"]).status_code != 200


def test_a_failing_run_keeps_the_log_and_the_switch_works(
    client, db, gh_catalog, maker
):
    write(
        maker, "models/names/maker/maker.py", "raise SystemExit('bad wall')\n" + MAKER
    )
    project = _ready(db, gh_catalog, maker)
    headers = _owner(db, gh_catalog)
    # The form cannot be read when importing the script exits.
    form = client.get(f"/api/v1/projects/{project.id}/customizer", headers=headers)
    assert not form.json()["available"]
    assert "bad wall" in form.json()["error"]

    write(
        maker,
        "models/names/maker/maker.py",
        MAKER.replace(
            "    out = pathlib", "    raise SystemExit('bad wall')\n    out = pathlib"
        ),
    )
    project = _ready(db, gh_catalog, maker)
    run = client.post(
        f"/api/v1/projects/{project.id}/customizer/runs",
        headers=headers,
        json={"params": {}},
    ).json()
    runs.execute(db, uuid.UUID(run["id"]))
    failed = client.get(f"/api/v1/customizer-runs/{run['id']}", headers=headers).json()
    assert failed["status"] == "failed"
    assert failed["error"] == "bad wall"

    off = client.patch(
        f"/api/v1/projects/{project.id}/customizer",
        headers=headers,
        json={"enabled": False},
    )
    assert off.json()["enabled"] is False
    refused = client.post(
        f"/api/v1/projects/{project.id}/customizer/runs",
        headers=headers,
        json={"params": {"name_text": "x"}},
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "CUSTOMIZER_DISABLED"


def test_scripts_that_name_the_fonts_folder_get_it(db, gh_catalog, maker):
    write(
        maker,
        "models/names/swatch/README.md",
        "---\ncustomize:\n  script: s.py\n---\n",
    )
    write(
        maker,
        "models/names/swatch/s.py",
        'import os\nFONT = os.path.join("..", "..", "fonts", "Lobster-Regular.ttf")\n',
    )
    do_sync(db, gh_catalog, maker)
    projects = live(db, gh_catalog)
    swatch, _missing = rundir.resolve_inputs(db, projects["names/swatch"])
    assert "fonts/Lobster-Regular.ttf" in {p.rel for p in swatch}
    plain, _missing = rundir.resolve_inputs(db, projects["names/maker"])
    assert not any(p.rel.startswith("fonts/") for p in plain)


def test_a_sibling_named_in_the_scripts_comes_whole(db, gh_catalog, maker):
    write(
        maker,
        "models/names/engraved/README.md",
        "---\ncustomize:\n  script: e.py\n---\n",
    )
    write(
        maker,
        "models/names/engraved/e.py",
        'SOURCE = HERE.parent / "blank" / "Blank.3mf"\n',
    )
    write(maker, "models/names/blank/Blank.3mf", "solid")
    do_sync(db, gh_catalog, maker)
    projects = live(db, gh_catalog)
    placed, _missing = rundir.resolve_inputs(db, projects["names/engraved"])
    assert "models/names/blank/Blank.3mf" in {p.rel for p in placed}
    other, _missing = rundir.resolve_inputs(db, projects["names/maker"])
    assert "models/names/blank/Blank.3mf" not in {p.rel for p in other}


def test_saved_defaults_start_the_form(client, db, gh_catalog, maker):
    project = _ready(db, gh_catalog, maker)
    headers = _owner(db, gh_catalog)
    url = f"/api/v1/projects/{project.id}/customizer"
    assert client.get(url, headers=headers).json()["saved"] is None

    saved = client.put(
        f"{url}/defaults", headers=headers, json={"params": {"name_text": "Ana"}}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["saved"]["name_text"] == "Ana"
    assert saved.json()["saved"]["depth"] == 1.5  # README default kept too
    assert client.get(url, headers=headers).json()["saved"]["name_text"] == "Ana"

    bad = client.put(
        f"{url}/defaults", headers=headers, json={"params": {"style": "../../etc"}}
    )
    assert bad.status_code == 422
    assert client.get(url, headers=headers).json()["saved"]["name_text"] == "Ana"

    cleared = client.delete(f"{url}/defaults", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["saved"] is None
