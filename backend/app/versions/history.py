"""Recording versions. Everything that changes a project's files calls this.

Kept free of the rest of the application, which imports it from all over.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit_log.models import ActionChannel
from app.projects.models import FileOrigin, Project, ProjectFile
from app.versions.models import ProjectVersion, ProjectVersionFile, VersionEvent


def lock(db: Session, project: Project) -> int | None:
    """Have the project to oneself until the commit, and its version now.

    Called before a change reads what is there, so two at once cannot
    both start from the same version.
    """
    db.flush()
    db.refresh(project, attribute_names=["version"], with_for_update=True)
    return project.version


def current_files(db: Session, project_id: uuid.UUID) -> list[ProjectFile]:
    """The project's own files, as they are."""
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


def version_files(db: Session, version_id: uuid.UUID) -> list[ProjectVersionFile]:
    """The files a version lists."""
    return list(
        db.scalars(
            select(ProjectVersionFile)
            .where(ProjectVersionFile.version_id == version_id)
            .order_by(ProjectVersionFile.rel_path)
        )
    )


def find(db: Session, project_id: uuid.UUID, number: int) -> ProjectVersion | None:
    """A project's version by its number."""
    return db.scalar(
        select(ProjectVersion).where(
            ProjectVersion.project_id == project_id, ProjectVersion.number == number
        )
    )


def record(  # noqa: PLR0913 — each a distinct fact about the version
    db: Session,
    project: Project,
    event: VersionEvent,
    *,
    user_id: uuid.UUID | None,
    channel: ActionChannel,
    message: str = "",
    renames: dict[str, str] | None = None,
    restored_from: int | None = None,
) -> ProjectVersion | None:
    """Make a version of the project as it is now. No commit.

    In the transaction of the change it records (FR-326). None when
    nothing changed, or when a repository owns the project's text: then
    git is its history. ``renames`` is new path to old.
    """
    from app.projects.service import is_editable  # noqa: PLC0415 — avoids a cycle

    if not is_editable(db, project):
        return None
    number = lock(db, project) or 0
    files = current_files(db, project.id)
    if number:
        last = find(db, project.id, number)
        if (
            last is not None
            and last.path == project.path
            and {f.rel_path: f.content_hash for f in version_files(db, last.id)}
            == {f.rel_path: f.content_hash for f in files}
        ):
            return None
    version = ProjectVersion(
        project_id=project.id,
        number=number + 1,
        path=project.path,
        event=event.value,
        message=message.strip(),
        author_user_id=user_id,
        channel=channel,
        restored_from=restored_from,
    )
    db.add(version)
    db.flush()
    db.add_all(
        ProjectVersionFile(
            version_id=version.id,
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
    project.version = version.number
    db.flush()
    return version
