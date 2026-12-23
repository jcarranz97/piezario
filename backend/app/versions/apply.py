"""Turning a project's files into another list of them, at once."""

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.catalogs.models import Catalog
from app.imports.kinds import classify
from app.models import utcnow
from app.projects.models import FileOrigin, Project, ProjectFile
from app.versions import history
from app.versions.models import ProjectVersionFile


@dataclass(frozen=True)
class Content:
    """Stored bytes."""

    sha: str
    key: str
    size: int

    @classmethod
    def of(cls, f: ProjectFile | ProjectVersionFile) -> "Content":
        """What a file holds."""
        return cls(f.content_hash, f.storage_key, f.size_bytes)


def replace_files(  # noqa: PLR0913, PLR0917 — the project, and what it becomes
    db: Session,
    project: Project,
    catalog: Catalog,
    wanted: dict[str, Content],
    user_id: uuid.UUID,
    renames: dict[str, str] | None = None,
) -> None:
    """Make ``wanted`` the project's files, and derive all that follows.

    The caller holds the project's lock, records the version and commits.
    ``renames``, new path to old, keep the file's row, and with it the
    slices and the cover that point at it.
    """
    from app.projects.editing import rederive  # noqa: PLC0415 — avoids cycles
    from app.sources.sync import refresh_counters  # noqa: PLC0415
    from app.uploads.service import is_output  # noqa: PLC0415

    now = {f.rel_path: f for f in history.current_files(db, project.id)}
    moving = {
        new: now[old]
        for new, old in (renames or {}).items()
        if old in now and old not in wanted and new in wanted and new not in now
    }
    kept_rows = {f.id for f in moving.values()}
    for path, row in now.items():
        if path not in wanted and row.id not in kept_rows:
            row.active = False
    db.flush()
    for path, row in moving.items():
        row.rel_path = path
        now[path] = row
    for path, content in wanted.items():
        row = now.get(path)
        if row is None:
            row = ProjectFile(
                project_id=project.id, rel_path=path, origin=FileOrigin.UPLOAD
            )
            db.add(row)
        elif row.content_hash == content.sha and path not in moving:
            continue
        row.kind = classify(path)
        row.is_output = is_output(project, path, catalog.output_dirs)
        row.content_hash, row.storage_key = content.sha, content.key
        row.size_bytes = content.size
        row.origin, row.uploaded_by_user_id = FileOrigin.UPLOAD, user_id
    db.flush()
    db.refresh(project, attribute_names=["cover_file_id"])
    rederive(db, project)
    project.content_updated_at = utcnow()
    refresh_counters(db, catalog)
