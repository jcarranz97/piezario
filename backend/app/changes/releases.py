"""Releases: the change everybody uses (FR-340 to FR-342)."""

import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.audit_log import service as audit
from app.audit_log.models import ActionChannel
from app.catalogs.models import Catalog
from app.changes import apply, history
from app.changes.exceptions import (
    AlreadyReleasedError,
    ChangeNotFoundError,
    ChangePurgedError,
)
from app.changes.history import Entry
from app.changes.models import ProjectRelease
from app.projects.models import Project


@dataclass(frozen=True)
class Wanted:
    """A project to release, and at which change; the latest if none."""

    project: Project
    change: int | None = None


def latest(db: Session, project_id: uuid.UUID) -> ProjectRelease | None:
    """A project's last release."""
    return db.scalar(
        select(ProjectRelease)
        .where(ProjectRelease.project_id == project_id)
        .order_by(ProjectRelease.number.desc())
        .limit(1)
    )


def find(db: Session, project_id: uuid.UUID, number: int) -> ProjectRelease | None:
    """A release by its number."""
    return db.scalar(
        select(ProjectRelease).where(
            ProjectRelease.project_id == project_id, ProjectRelease.number == number
        )
    )


def adopt(
    db: Session,
    origin: Project,
    *,
    user_id: uuid.UUID | None,
    channel: ActionChannel,
) -> None:
    """Release a project whose files are its latest change already. No commit."""
    origin.release, origin.released_change = (origin.release or 0) + 1, origin.head
    db.add(
        ProjectRelease(
            project_id=origin.id,
            number=origin.release,
            change=origin.head,
            notes="",
            author_user_id=user_id,
            channel=channel,
        )
    )
    db.flush()


def hand_over(db: Session, origin: Project) -> None:
    """Leave a project to the repository that now has it. No commit.

    With the files of its latest change, released or not: from here on git
    is its history, and what was uploaded to it is seen by everybody.
    """
    head = history.lock(db, origin)
    if head is None:
        return
    change = history.find(db, origin.id, head)
    if change is not None and head != origin.released_change:
        apply.replace_files(
            db,
            origin,
            db.get_one(Catalog, origin.catalog_id),
            {
                f.rel_path: Entry.of(f)
                for f in history.change_files(db, change.id)
                if not f.purged
            },
            change.author_user_id,
        )
    origin.head = origin.released_change = origin.release = None
    db.execute(update(Project).where(Project.copy_of == origin.id).values(active=False))
    db.flush()


def release(  # noqa: PLR0913 — what is said of the release
    db: Session,
    origin: Project,
    number: int | None,
    notes: str,
    *,
    user_id: uuid.UUID | None,
    channel: ActionChannel,
) -> ProjectRelease:
    """Make a change the one everybody uses. No commit.

    An older one too: that is how a bad release is taken back.
    """
    from app.sources.sync import refresh_counters  # noqa: PLC0415 — avoids a cycle

    head = history.lock(db, origin)
    number = number or head or 0
    change = history.find(db, origin.id, number)
    if change is None:
        raise ChangeNotFoundError
    if number == origin.released_change:
        raise AlreadyReleasedError(origin.path, number)
    files = history.change_files(db, change.id)
    if purged := [f.rel_path for f in files if f.purged]:
        raise ChangePurgedError(purged)
    catalog = db.get_one(Catalog, origin.catalog_id)
    now = {f.rel_path: f.content_hash for f in history.current_files(db, origin.id)}
    apply.replace_files(
        db,
        origin,
        catalog,
        {f.rel_path: Entry.of(f) for f in files},
        change.author_user_id,
        apply.renamed_by_content(now, {f.rel_path: f.content_hash for f in files}),
    )
    made = ProjectRelease(
        project_id=origin.id,
        number=(origin.release or 0) + 1,
        change=number,
        notes=notes.strip(),
        author_user_id=user_id,
        channel=channel,
    )
    db.add(made)
    origin.release, origin.released_change = made.number, number
    refresh_counters(db, catalog)
    audit.record(
        db,
        actor_user_id=user_id,
        channel=channel,
        catalog_id=origin.catalog_id,
        action="PROJECT_RELEASED",
        target_type="project",
        target_id=origin.id,
        details={"path": origin.path, "release": made.number, "change": number},
    )
    db.flush()
    return made
