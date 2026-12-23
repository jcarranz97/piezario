"""Assembling a run directory (FR-274).

The sandbox sees nothing but its run directory, so everything a
generator reads is copied in first, laid out as in the catalog::

    runs/<id>/
    └── models/
        ├── <project path>/          the project's files; the workdir
        └── <other project>/<file>   each declared input

Inputs are the ``customize.inputs`` paths, relative to the project and
resolved inside the catalog to a file another (or the same) project
holds. Everything is world-writable inside the directory: the sandbox
runs as another user, and some generators write beside their script.
"""

import posixpath
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.assets.models import AssetTree, CatalogAsset
from app.changes import history
from app.changes.history import Entry
from app.customizer.runner import runs_root
from app.projects.models import FileOrigin, Project, ProjectFile

MODELS = "models"

# What a project's scripts do, read from their text: which libraries
# they import, and which catalog folders they reach by path.
TRAITS = {
    "freecad": re.compile(rb"^\s*(import|from)\s+FreeCAD\b", re.MULTILINE),
    "build123d": re.compile(rb"^\s*(import|from)\s+build123d\b", re.MULTILINE),
    "fonts": re.compile(rb"""["'/\\]fonts["'/\\]"""),
    "icons": re.compile(rb"""["'/\\]icons["'/\\]"""),
}
SCAN_BYTES = 2 * 1024 * 1024
# Script hashes -> traits; scripts are read again only when one changes.
_traits: dict[tuple[str, ...], frozenset[str]] = {}
# (script hashes, candidate names) -> the names the scripts quote.
_quoted: dict[tuple[tuple[str, ...], tuple[str, ...]], frozenset[str]] = {}


@dataclass(frozen=True)
class Placed:
    """A file to copy in: where it goes, relative to the run directory."""

    rel: str
    storage_key: str
    content_hash: str


def project_files(db: Session, project: Project) -> list[ProjectFile]:
    """All of the project's own files, its output folders included.

    ``output_dirs`` also holds what generators read — patterns,
    references, parts libraries — so nothing is left out. What a run
    produced is told apart by modification time (``stamps``), not by
    folder.
    """
    return list(
        db.scalars(
            select(ProjectFile)
            .where(
                ProjectFile.project_id == project.id,
                ProjectFile.active,
                ProjectFile.origin != FileOrigin.GENERATED,
            )
            .order_by(ProjectFile.rel_path)
        )
    )


def _declared_inputs(project: Project) -> list[str]:
    raw = (project.customize or {}).get("inputs")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [str(v).strip() for v in raw if str(v).strip()]  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


def script_traits(db: Session, project: Project) -> frozenset[str]:
    """Which ``TRAITS`` the project's own scripts show."""
    scripts = [f for f in project_files(db, project) if f.rel_path.endswith(".py")]
    key = tuple(sorted(f.content_hash for f in scripts))
    if key not in _traits:
        found: set[str] = set()
        for f in scripts:
            with storage.open_blob(f.storage_key) as handle:
                text = handle.read(SCAN_BYTES)
            found |= {name for name, rx in TRAITS.items() if rx.search(text)}
        _traits[key] = frozenset(found)
    return _traits[key]


def quoted_names(db: Session, project: Project, names: set[str]) -> frozenset[str]:
    """Which of ``names`` the project's scripts write as a quoted string."""
    scripts = [f for f in project_files(db, project) if f.rel_path.endswith(".py")]
    key = (tuple(sorted(f.content_hash for f in scripts)), tuple(sorted(names)))
    if key not in _quoted:
        found: set[str] = set()
        for f in scripts:
            with storage.open_blob(f.storage_key) as handle:
                text = handle.read(SCAN_BYTES)
            found |= {
                n
                for n in names
                if re.search(rb"""["']""" + re.escape(n.encode()) + rb"""["'/]""", text)
            }
        _quoted[key] = frozenset(found)
    return _quoted[key]


def catalog_trees(db: Session, project: Project) -> list[Placed]:
    """The whole fonts or icons tree, for scripts that reach it by path.

    A generator's default font is often the catalog's own file
    (``../../fonts/Overpass/…``), as it was on the desktop. Only the
    trees a project's scripts name are copied, so other runs stay light
    and a new font does not re-read every form.
    """
    traits = script_traits(db, project)
    trees = [t for t in (AssetTree.FONTS, AssetTree.ICONS) if t.value in traits]
    if not trees:
        return []
    rows = db.scalars(
        select(CatalogAsset)
        .where(
            CatalogAsset.catalog_id == project.catalog_id,
            CatalogAsset.tree.in_(trees),
            CatalogAsset.active,
        )
        .order_by(CatalogAsset.tree, CatalogAsset.rel_path)
    )
    return [
        Placed(f"{a.tree.value}/{a.rel_path}", a.storage_key, a.content_hash)
        for a in rows
    ]


def sibling_scripts(db: Session, project: Project) -> list[Placed]:
    """Files of the projects beside this one.

    Generators reach next door by path (``../mx-keycap``) for shared
    modules, as they could when run in place on the desktop; giving a
    run its siblings' scripts keeps those working without an ``inputs:``
    line for each. A sibling the scripts name as a string
    (``HERE.parent / "multi-color" / "Pencil.3mf"``) comes whole, since
    what they read from it may be a model, not a script.
    """
    parent = posixpath.dirname(project.path)
    siblings = {
        p.id: p
        for p in db.scalars(
            select(Project).where(
                Project.catalog_id == project.catalog_id,
                Project.listed(),
                Project.id != project.origin_id,
            )
        )
        if posixpath.dirname(p.path) == parent
    }
    if not siblings:
        return []
    names = {posixpath.basename(p.path): p.id for p in siblings.values()}
    whole = [names[n] for n in quoted_names(db, project, set(names))]
    return [
        Placed(f"{MODELS}/{p.path}/{f.rel_path}", f.storage_key, f.content_hash)
        for p in siblings.values()
        for f in _neighbours_files(db, project, p)
        if p.id in whole or (not f.is_output and f.rel_path.lower().endswith(".py"))
    ]


def _neighbours_files(db: Session, project: Project, other: Project) -> list[Entry]:
    """Another project's files, as ``project`` should find them.

    The released ones for a release. For a change being tried, the latest:
    two projects altered together can then be tried together.
    """
    if (
        project.copy_of is not None
        and other.head is not None
        and other.head != other.released_change
    ):
        change = history.find(db, other.id, other.head)
        if change is not None:
            return [
                Entry.of(f) for f in history.change_files(db, change.id) if not f.purged
            ]
    return [Entry.of(f) for f in history.current_files(db, other.id)]


def neighbours(db: Session, project: Project) -> list[Project]:
    """The other projects whose files a generator reads, by name or by path."""
    reached = {
        posixpath.dirname(p.rel).removeprefix(f"{MODELS}/")
        for p in resolve_inputs(db, project)[0]
        if p.rel.startswith(f"{MODELS}/")
    }
    return [
        p
        for p in db.scalars(
            select(Project)
            .where(
                Project.catalog_id == project.catalog_id,
                Project.listed(),
                Project.id != project.origin_id,
            )
            .order_by(Project.path)
        )
        if any(r == p.path or r.startswith(f"{p.path}/") for r in reached)
    ]


def resolve_inputs(db: Session, project: Project) -> tuple[list[Placed], list[str]]:
    """Files a run needs from elsewhere, and declared ones that are missing.

    The sibling projects' scripts, the fonts or icons tree when the
    scripts name it, plus the declared ``customize.inputs``.
    A declared path that leaves the catalog, or names no file any project
    holds, is reported rather than guessed (FR-274).
    """
    placed: list[Placed] = sibling_scripts(db, project) + catalog_trees(db, project)
    missing: list[str] = []
    for raw in _declared_inputs(project):
        target = posixpath.normpath(posixpath.join(project.path, raw))
        if target.startswith(("../", "/")) or target in {"..", "."}:
            missing.append(raw)
            continue
        owners = db.scalars(
            select(Project).where(
                Project.catalog_id == project.catalog_id, Project.listed()
            )
        ).all()
        owner = max(
            (p for p in owners if target.startswith(p.path + "/")),
            key=lambda p: len(p.path),
            default=None,
        )
        inside = target[len(owner.path) + 1 :] if owner is not None else ""
        # Its own files are those of the change it is.
        files = (
            []
            if owner is None
            else [Entry.of(x) for x in project_files(db, project)]
            if owner.id == project.origin_id
            else _neighbours_files(db, project, owner)
        )
        f = next((x for x in files if x.rel_path == inside), None)
        if f is None:
            missing.append(raw)
            continue
        placed.append(Placed(f"{MODELS}/{target}", f.storage_key, f.content_hash))
    return placed, missing


def workdir(project: Project) -> str:
    """The project's folder, relative to the run directory."""
    return f"{MODELS}/{project.path}"


def assemble(run_id: uuid.UUID, files: list[Placed]) -> Path:
    """Copy the files into a fresh run directory and return it."""
    root = runs_root() / str(run_id)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    root_resolved = root.resolve()
    for item in files:
        dest = (root / item.rel).resolve()
        if not dest.is_relative_to(root_resolved):
            continue  # paths are built here, but never write outside
        dest.parent.mkdir(parents=True, exist_ok=True)
        with storage.open_blob(item.storage_key) as src, dest.open("wb") as out:
            shutil.copyfileobj(src, out)
    for path in [root, *root.rglob("*")]:
        path.chmod(0o777 if path.is_dir() else 0o666)
    return root


def stamps(root: Path) -> dict[str, tuple[int, int]]:
    """Every file's size and modification time, right after assembly."""
    out: dict[str, tuple[int, int]] = {}
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            st = path.stat()
            out[path.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns)
    return out


def remove(run_id: uuid.UUID) -> None:
    """Delete a run directory."""
    shutil.rmtree(runs_root() / str(run_id), ignore_errors=True)
