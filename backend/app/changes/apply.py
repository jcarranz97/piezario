"""Turning a project's files into another list of them, at once."""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.catalogs.models import Catalog
from app.changes import history
from app.changes.history import Entry
from app.imports.kinds import classify
from app.models import utcnow
from app.projects.models import FileOrigin, Project, ProjectFile
from app.slices.models import SliceSummary


def renamed_by_content(before: dict[str, str], after: dict[str, str]) -> dict[str, str]:
    """New path to old, for files that only changed name. Both by hash."""
    gone = {h: p for p, h in sorted(before.items(), reverse=True) if p not in after}
    out: dict[str, str] = {}
    for path, sha in sorted(after.items()):
        if path not in before and sha in gone:
            out[path] = gone.pop(sha)
    return out


def _known_slices(db: Session, project: Project, *, fresh: set[uuid.UUID]) -> None:
    """Give new files what is known of their content, so a price is there at once.

    What is not known is read in the background, as an upload's is.
    """
    rows = [
        f
        for f in history.current_files(db, project.id)
        if f.id in fresh and f.rel_path.lower().endswith(".3mf")
    ]
    db.execute(delete(SliceSummary).where(SliceSummary.project_file_id.in_(fresh)))
    for f in rows:
        # The latest: one saved from the Lab knows the spools it was given.
        twin = db.scalar(
            select(SliceSummary)
            .where(SliceSummary.content_hash == f.content_hash)
            .order_by(SliceSummary.created_at.desc())
            .limit(1)
        )
        if twin is not None:
            columns = SliceSummary.__table__.columns.keys()
            same = {
                c: getattr(twin, c)
                for c in columns
                if c not in {"id", "project_file_id", "created_at"}
            }
            db.add(SliceSummary(project_file_id=f.id, **same))
    db.flush()


def replace_files(  # noqa: PLR0913, PLR0917 — the project, and what it becomes
    db: Session,
    project: Project,
    catalog: Catalog,
    wanted: dict[str, Entry],
    user_id: uuid.UUID | None,
    renames: dict[str, str] | None = None,
) -> None:
    """Make ``wanted`` a row's files, and derive all that follows. No commit.

    For two callers alone: a release, and a working copy being made.
    ``renames``, new path to old, keep the file's row, and with it the
    slices and the cover that point at it.
    """
    from app.projects.editing import rederive  # noqa: PLC0415 — avoids cycles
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
    touched: list[ProjectFile] = []
    for path, content in wanted.items():
        row = now.get(path)
        if row is None:
            row = ProjectFile(
                project_id=project.id, rel_path=path, origin=FileOrigin.UPLOAD
            )
            db.add(row)
            touched.append(row)
        elif row.content_hash != content.content_hash:
            touched.append(row)
        elif path not in moving:
            continue
        row.kind = classify(path)
        row.is_output = is_output(project, path, catalog.output_dirs)
        row.content_hash = content.content_hash
        row.storage_key = content.storage_key
        row.size_bytes = content.size_bytes
        row.origin, row.uploaded_by_user_id = FileOrigin.UPLOAD, user_id
    db.flush()
    _known_slices(db, project, fresh={f.id for f in touched})
    if project.cover_file_id is not None:
        db.refresh(project, attribute_names=["cover_file_id"])
    rederive(db, project)
    project.content_updated_at = utcnow()
    db.flush()
