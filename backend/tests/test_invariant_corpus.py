"""The backend walker against the shared invariant corpus."""

import json
from pathlib import Path

from app.imports.catalog_config import read_catalog_config
from app.imports.walker import walk

CORPUS = Path(__file__).resolve().parents[2] / "fixtures" / "invariant"


def test_walker_matches_the_corpus():
    expected = json.loads((CORPUS / "expected.json").read_text())["projects"]
    config = read_catalog_config(CORPUS)
    assert config.exclude is not None
    assert config.output_dirs is not None
    found = walk(
        CORPUS / config.models_dir,
        exclude=config.exclude,
        output_dirs=config.output_dirs,
    )
    actual = [
        {"path": p.path, "files": sorted(f.rel_path for f in p.files)} for p in found
    ]
    assert actual == expected
