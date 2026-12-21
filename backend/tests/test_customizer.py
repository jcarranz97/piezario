"""Introspection and the sandbox runner (FR-272, FR-274, FR-275, NFR-011)."""

from pathlib import Path

import pytest

from app.config import settings
from app.customizer import introspect, rundir
from app.customizer.runner import Command, KubernetesRunner
from tests.conftest import write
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
    assert [p.path for p in introspect.pending(db)] == ["names/tag"]
    introspect.run_batch(db)
    schema = live(db, gh_catalog)["names/tag"].customize_schema
    assert schema is not None
    assert "--height" in {p["opt"] for p in schema["params"]}


def test_inputs_outside_the_catalog_are_reported(db, gh_catalog, custom):
    do_sync(db, gh_catalog, custom)
    broken = live(db, gh_catalog)["names/broken"]
    placed, missing = rundir.resolve_inputs(db, broken)
    assert placed == []
    assert missing == ["../../../etc/passwd"]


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
