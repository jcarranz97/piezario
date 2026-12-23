"""Recording changes. Whatever alters a project's files ends here.

Kept free of the rest of the application, which imports it from all over.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit_log.models import ActionChannel
from app.changes.models import ChangeEvent, ProjectChange, ProjectChangeFile
from app.imports.kinds import FileKind
from app.projects.models import FileOrigin, Project, ProjectFile


@dataclass(frozen=True)
class Entry:
    """A file by its path, and the stored bytes it holds."""

    rel_path: str
    kind: FileKind
    is_output: bool
    size_bytes: int
    content_hash: str
    storage_key: str

    @classmethod
    def of(cls, f: ProjectFile | ProjectChangeFile) -> "Entry":
        """The same, out of a row."""
        return cls(
            f.rel_path,
            f.kind,
            f.is_output,
            f.size_bytes,
            f.content_hash,
            f.storage_key,
        )


def lock(db: Session, origin: Project) -> int | None:
    """Have the project to oneself until the commit, and its latest change.

    Called before a change reads what is there, so two at once cannot
    both start from the same one.
    """
    db.flush()
    db.refresh(
        origin,
        attribute_names=["head", "released_change", "release"],
        with_for_update=True,
    )
    return origin.head


def current_files(db: Session, project_id: uuid.UUID) -> list[ProjectFile]:
    """The files of a project's row, or of a working copy's."""
    return list(
        db.scalars(
            select(ProjectFile)
            .where(
                ProjectFile.project_id == project_id,
                ProjectFile.active,
                ProjectFile.origin != FileOrigin.GENERATED,
            )
            .order_by(ProjectFile.rel_path)
        )
    )


def change_files(db: Session, change_id: uuid.UUID) -> list[ProjectChangeFile]:
    """The files a change lists."""
    return list(
        db.scalars(
            select(ProjectChangeFile)
            .where(ProjectChangeFile.change_id == change_id)
            .order_by(ProjectChangeFile.rel_path)
        )
    )


def find(db: Session, project_id: uuid.UUID, number: int) -> ProjectChange | None:
    """A project's change by its number."""
    return db.scalar(
        select(ProjectChange).where(
            ProjectChange.project_id == project_id, ProjectChange.number == number
        )
    )


def record(  # noqa: PLR0913 — each a distinct fact about the change
    db: Session,
    origin: Project,
    event: ChangeEvent,
    files: Iterable[Entry],
    *,
    user_id: uuid.UUID | None,
    channel: ActionChannel,
    message: str = "",
    renames: dict[str, str] | None = None,
    restored_from: int | None = None,
    always: bool = False,
) -> ProjectChange | None:
    """Write down a project's next change. No commit.

    What everybody uses is not touched: that is a release's to do. None
    when nothing is different from the latest change, unless ``always``.
    ``renames`` is new path to old.
    """
    files = sorted(files, key=lambda f: f.rel_path)
    number = lock(db, origin) or 0
    last = find(db, origin.id, number) if number else None
    if (
        last is not None
        and not always
        and {f.rel_path: f.content_hash for f in change_files(db, last.id)}
        == {f.rel_path: f.content_hash for f in files}
    ):
        return None
    change = ProjectChange(
        project_id=origin.id,
        number=number + 1,
        path=origin.path,
        event=event.value,
        message=message.strip(),
        author_user_id=user_id,
        channel=channel,
        restored_from=restored_from,
    )
    db.add(change)
    db.flush()
    db.add_all(
        ProjectChangeFile(
            change_id=change.id,
            rel_path=f.rel_path,
            kind=f.kind,
            is_output=f.is_output,
            size_bytes=f.size_bytes,
            content_hash=f.content_hash,
            storage_key=f.storage_key,
            renamed_from=(renames or {}).get(f.rel_path),
        )
        for f in files
    )
    origin.head = change.number
    db.flush()
    return change
