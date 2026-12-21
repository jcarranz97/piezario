"""Frontmatter coercion, derivation and pattern matching."""

import datetime as dt
from decimal import Decimal
from pathlib import Path

from app.imports import frontmatter
from app.imports.derive import derive, description_from_body, title_from_name
from app.imports.kinds import FileKind, capabilities_for, classify
from app.imports.patterns import is_excluded, matches_pattern
from app.imports.walker import walk


def parse(text: str) -> frontmatter.Frontmatter:
    yaml_text, _ = frontmatter.split(f"---\n{text}\n---\nbody")
    return frontmatter.parse(yaml_text)


def test_split_without_frontmatter_keeps_the_body():
    assert frontmatter.split("# Title\n\ntext") == (None, "# Title\n\ntext")
    assert frontmatter.split("﻿---\na: 1\n---\nbody") == ("a: 1", "body")


def test_lists_tags_and_aliases():
    meta = parse(
        "tags: [Keychain, keychain, Pets]\n"
        "material: PLA, petg, PETG\n"
        "printer: [P1S]\n"
        "profile: fine\n"
    )
    assert meta.tags == ["keychain", "pets"]  # FR-068
    assert meta.materials == ["PLA", "petg"]  # case kept, de-duplicated
    assert meta.printers == ["P1S"]
    assert meta.profiles == ["fine"]  # FR-069 singular aliases


def test_numbers_dates_and_enums():
    meta = parse(
        "date: 2026-07-08\n"
        "failure_risk: Extreme\n"
        "labor_basis: PLATE\n"
        "yield: 0\n"
        "packaging_cost: 12.5\n"
        "labor_minutes: -3\n"
        "markup_percent: '40'\n"
    )
    assert meta.date == dt.date(2026, 7, 8)  # an unquoted date object
    assert meta.failure_risk is None  # FR-070: unknown means unset
    assert meta.labor_basis == "plate"
    assert meta.yield_units == 1  # FR-072
    assert meta.shipping_cost == Decimal("12.5")  # FR-069 alias
    assert meta.labor_minutes is None  # negative means unset
    assert meta.markup_percent == Decimal(40)


def test_unknown_keys_are_kept_verbatim():
    meta = parse(
        "title: Joint study\n"
        "revisions:\n"
        "  A: {date: 2026-01-02, note: first}\n"
        "components:\n"
        "  - model: clickers/base\n"
        "    qty: 2\n"
    )
    assert meta.extra["revisions"] == {"A": {"date": "2026-01-02", "note": "first"}}
    assert meta.is_kit
    assert "title" not in meta.extra


def test_bad_frontmatter_is_a_warning_not_an_error():
    meta = frontmatter.parse("title: [unclosed")
    assert meta.title is None
    assert meta.warnings


def test_title_and_description_fallbacks():
    assert title_from_name("ysisi-nametag") == "Ysisi nametag"
    assert title_from_name("mx_clicker__base") == "Mx clicker base"
    body = "# Heading\n\n![img](a.png)\n\nThe *first* real `paragraph`\nwraps.\n\nNext."
    assert description_from_body(body) == "The first real paragraph wraps."


def test_kinds_and_capabilities():
    assert classify("plate.gcode.3mf") is FileKind.PRINT
    assert classify("board.kicad_pcb") is FileKind.ELECTRONICS
    assert classify("README") is FileKind.OTHER
    assert classify(".hidden") is FileKind.OTHER
    assert capabilities_for([FileKind.MESH, FileKind.SCRIPT], kit=True) == [
        "printable",
        "parametric",
        "kit",
    ]


def test_patterns():
    assert matches_pattern("VENV", "a/VENV", ["venv"])
    assert matches_pattern("old.bak", "x/old.bak", ["*.bak"])
    assert not matches_pattern("bak", "x/y.bak/bak", ["x/*"])  # one segment
    assert matches_pattern("y", "x/y", ["x/*"])
    assert is_excluded(".git", ".git", [])


def test_cover_order(tmp_path: Path):
    project = tmp_path / "models" / "p"
    project.mkdir(parents=True)
    for name in ("a.png", "b_render.png", "z.stl"):
        (project / name).write_text("x")
    (project / "README.md").write_text("---\ncover: missing.png\n---\nHi")
    [walked] = walk(tmp_path / "models", exclude=[], output_dirs=["out"])
    assert derive(walked).cover == "b_render.png"
    (project / "README.md").write_text("---\ncover: a.png\n---\nHi")
    assert derive(walked).cover == "a.png"


def test_symlinks_are_never_followed(tmp_path: Path):
    secret = tmp_path / "secret.txt"
    secret.write_text("password")
    models = tmp_path / "models"
    (models / "p").mkdir(parents=True)
    (models / "p" / "part.stl").write_text("x")
    (models / "p" / "leak.txt").symlink_to(secret)
    (models / "linked-dir").symlink_to(tmp_path)
    [project] = walk(models, exclude=[], output_dirs=["out"])
    assert [f.rel_path for f in project.files] == ["part.stl"]
