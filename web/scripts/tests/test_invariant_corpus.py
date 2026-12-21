"""The thumbnail script's model discovery against the shared corpus.

`fixtures/invariant` is also run by the hosted importer and by `walk()` in
`web/lib/catalog.ts`, so the three implementations of the folder-is-a-model
rule cannot drift apart.
"""

from __future__ import annotations

import json
from pathlib import Path

import thumbnail

CORPUS = Path(__file__).resolve().parents[3] / "fixtures" / "invariant"


def test_find_model_dirs_matches_the_corpus() -> None:
    expected = [p["path"] for p in json.loads((CORPUS / "expected.json").read_text())["projects"]]
    root = CORPUS / "models"
    exclude, outputs = thumbnail.load_config(root)
    found = thumbnail.find_model_dirs(root, exclude, outputs)
    assert sorted(p.relative_to(root).as_posix() for p in found) == expected
