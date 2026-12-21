"""The repository's fonts and icons trees, as a sync reads them (FR-297).

Staging walks and stores the files before the transaction, like the
projects; applying diffs them against the live rows. A file added on
the server is never removed here: identical content at the same path
becomes the repository's, different content keeps the server's copy
and is reported.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.assets import derive
from app.assets.models import AssetTree, CatalogAsset
from app.config import settings
from app.imports.patterns import is_excluded
from app.projects.models import FileOrigin

if TYPE_CHECKING:
    from app.sources.sync import Outcome


@dataclass
class StagedAsset:
    """A walked fonts or icons file, hashed and stored."""

    tree: AssetTree
    rel_path: str
    size: int
    sha256: str
    key: str
    meta: dict[str, object]


def _walk(
    root: Path, directory: Path, exclude: list[str], out: list[tuple[str, Path, int]]
) -> None:
    try:
        with os.scandir(directory) as it:
            entries = sorted(it, key=lambda e: e.name)
    except OSError:
        return
    for entry in entries:
        path = Path(entry.path)
        rel = path.relative_to(root).as_posix()
        if entry.is_symlink() or is_excluded(entry.name, rel, exclude):
            continue
        if entry.is_dir(follow_symlinks=False):
            _walk(root, path, exclude, out)
        elif entry.is_file(follow_symlinks=False):
            out.append((rel, path, entry.stat(follow_symlinks=False).st_size))


def stage_assets(
    catalog_id: uuid.UUID,
    trees: dict[AssetTree, Path],
    exclude: list[str],
    outcome: Outcome,
) -> list[StagedAsset]:
    """Walk each tree, keep what belongs, store it. No database."""
    staged: list[StagedAsset] = []
    for tree, root in trees.items():
        if not root.is_dir():
            continue
        found: list[tuple[str, Path, int]] = []
        _walk(root, root, exclude, found)
        for rel, path, size in found:
            name = path.name
            if not derive.belongs(tree, name):
                continue
            cap = (
                settings.MAX_FONT_BYTES
                if derive.is_font(name)
                else settings.MAX_ICON_FILE_BYTES
            )
            if size > cap:
                outcome.warn(
                    "ASSET_TOO_LARGE",
                    f"{tree.value}/{rel} is over {cap // 1024**2} MB and was skipped.",
                    path=f"{tree.value}/{rel}",
                )
                continue
            data = path.read_bytes()
            if not derive.looks_right(name, data):
                outcome.warn(
                    "ASSET_CONTENT_INVALID",
                    f"{tree.value}/{rel} is not the kind of file its name says, "
                    "so it was skipped.",
                    path=f"{tree.value}/{rel}",
                )
                continue
            sha, key = storage.save_bytes(data, catalog_id)
            staged.append(
                StagedAsset(
                    tree=tree,
                    rel_path=rel,
                    size=size,
                    sha256=sha,
                    key=key,
                    meta=derive.read_meta(name, data),
                )
            )
    return staged


def apply_assets(
    db: Session, catalog_id: uuid.UUID, staged: list[StagedAsset], outcome: Outcome
) -> None:
    """Bring the live rows in line with the repository. No commit."""
    live = {
        (a.tree, a.rel_path): a
        for a in db.scalars(
            select(CatalogAsset).where(
                CatalogAsset.catalog_id == catalog_id, CatalogAsset.active
            )
        )
    }
    seen: set[tuple[AssetTree, str]] = set()
    for s in staged:
        key = (s.tree, s.rel_path)
        seen.add(key)
        row = live.get(key)
        if row is not None and row.origin is FileOrigin.UPLOAD:
            if row.content_hash == s.sha256:
                row.origin = FileOrigin.GITHUB  # the repository caught up
                row.uploaded_by_user_id = None
            else:
                outcome.warn(
                    "ASSET_UPLOAD_SHADOWS_REPOSITORY_FILE",
                    f"{s.tree.value}/{s.rel_path} was added on the server, so "
                    "the repository's different copy was not imported.",
                    path=f"{s.tree.value}/{s.rel_path}",
                )
            continue
        if row is not None and row.content_hash == s.sha256:
            continue
        if row is None:
            row = CatalogAsset(
                catalog_id=catalog_id,
                tree=s.tree,
                rel_path=s.rel_path,
                origin=FileOrigin.GITHUB,
            )
            db.add(row)
        row.size_bytes, row.content_hash, row.storage_key = s.size, s.sha256, s.key
        row.meta = dict(s.meta)
        outcome.stats["assets_imported"] += 1
    for key, row in live.items():
        if key not in seen and row.origin is FileOrigin.GITHUB:
            row.active = False
            outcome.stats["assets_removed"] += 1
    db.flush()
