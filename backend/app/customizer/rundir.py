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
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.customizer.runner import runs_root
from app.projects.models import FileOrigin, Project, ProjectFile

MODELS = "models"


@dataclass(frozen=True)
class Placed:
    """A file to copy in: where it goes, relative to the run directory."""

    rel: str
    storage_key: str
    content_hash: str


def project_files(db: Session, project: Project) -> list[ProjectFile]:
    """The project's own files, without its committed outputs.

    A run writes its own; copying the repository's ``out/`` in would
    only cost time and blur which files the run produced.
    """
    return list(
        db.scalars(
            select(ProjectFile)
            .where(
                ProjectFile.project_id == project.id,
                ProjectFile.active,
                ProjectFile.origin != FileOrigin.GENERATED,
                ProjectFile.is_output.is_(False),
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


def sibling_scripts(db: Session, project: Project) -> list[Placed]:
    """The Python files of the projects beside this one.

    Generators reach next door by path (``../mx-keycap``) for shared
    modules, as they could when run in place on the desktop; giving a
    run its siblings' scripts keeps those working without an ``inputs:``
    line for each. Scripts only: models and outputs stay out.
    """
    parent = posixpath.dirname(project.path)
    siblings = {
        p.id: p
        for p in db.scalars(
            select(Project).where(
                Project.catalog_id == project.catalog_id,
                Project.active,
                Project.id != project.id,
            )
        )
        if posixpath.dirname(p.path) == parent
    }
    if not siblings:
        return []
    files = db.scalars(
        select(ProjectFile)
        .where(
            ProjectFile.project_id.in_(siblings),
            ProjectFile.active,
            ProjectFile.origin != FileOrigin.GENERATED,
            ProjectFile.is_output.is_(False),
            ProjectFile.rel_path.ilike("%.py"),
        )
        .order_by(ProjectFile.rel_path)
    )
    return [
        Placed(
            f"{MODELS}/{siblings[f.project_id].path}/{f.rel_path}",
            f.storage_key,
            f.content_hash,
        )
        for f in files
    ]


def resolve_inputs(db: Session, project: Project) -> tuple[list[Placed], list[str]]:
    """Files a run needs from elsewhere, and declared ones that are missing.

    The sibling projects' scripts, plus the declared ``customize.inputs``.
    A declared path that leaves the catalog, or names no file any project
    holds, is reported rather than guessed (FR-274).
    """
    placed: list[Placed] = sibling_scripts(db, project)
    missing: list[str] = []
    for raw in _declared_inputs(project):
        target = posixpath.normpath(posixpath.join(project.path, raw))
        if target.startswith(("../", "/")) or target in {"..", "."}:
            missing.append(raw)
            continue
        owners = db.scalars(
            select(Project).where(
                Project.catalog_id == project.catalog_id, Project.active
            )
        ).all()
        owner = max(
            (p for p in owners if target.startswith(p.path + "/")),
            key=lambda p: len(p.path),
            default=None,
        )
        f = (
            db.scalar(
                select(ProjectFile).where(
                    ProjectFile.project_id == owner.id,
                    ProjectFile.active,
                    ProjectFile.rel_path == target[len(owner.path) + 1 :],
                )
            )
            if owner is not None
            else None
        )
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


def remove(run_id: uuid.UUID) -> None:
    """Delete a run directory."""
    shutil.rmtree(runs_root() / str(run_id), ignore_errors=True)
