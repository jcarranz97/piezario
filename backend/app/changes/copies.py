"""Working copies: a project as one of its changes had it.

Everything that reads a project — its page, its price, its generator, the
Lab, a print — works from a row of ``projects`` and its files. So that a
change can be tried without teaching each of them about changes, opening
one makes a row of its own: hidden, never edited, its files pointing at
the bytes the change keeps. It takes no room in the store.

Anything that writes works on a copy too. ``begin`` gives a new one of the
latest change to alter freely, with the code that has always altered
projects, and ``finish`` writes down what it became as the next change,
whose copy it then is. The project itself, the one everybody uses, moves
only when somebody makes a release.
"""

import datetime as dt
import uuid

from sqlalchemy import delete, exists, select, update
from sqlalchemy.orm import Session

from app.audit_log.models import ActionChannel
from app.catalogs.models import Catalog
from app.changes import apply, history
from app.changes.exceptions import ChangeNotFoundError, OutOfDateError
from app.changes.history import Entry
from app.changes.models import ChangeEvent, ProjectChange
from app.customizer.models import CustomizerRun
from app.models import utcnow
from app.projects.models import Project, ProjectComponent, ProjectFile
from app.slices.models import SliceSummary
from app.uploads.models import Upload

UNUSED = dt.timedelta(days=30)
RECENT = dt.timedelta(days=1)
# Not a change's but the project's, whichever change is looked at.
SHARED = (
    "archived_at",
    "customize_defaults",
    "customize_defaults_by_user_id",
    "customize_defaults_at",
    "customize_enabled",
)
# What reading a form costs a sandbox to find out, and the same files give.
FORM = ("customize_schema", "customize_error", "customize_rev", "customize_checked_at")


def origin_of(db: Session, project: Project) -> Project:
    """The project itself, given it or a working copy of it."""
    return db.get_one(Project, project.copy_of) if project.copy_of else project


def share(db: Session, origin: Project) -> None:
    """Give every copy what is the project's and not a change's. No commit."""
    db.flush()
    db.execute(
        update(Project)
        .where(Project.copy_of == origin.id)
        .values({name: getattr(origin, name) for name in SHARED})
        .execution_options(synchronize_session="fetch")
    )


def _make(
    db: Session, origin: Project, files: dict[str, Entry], number: int | None
) -> Project:
    copy = Project(
        catalog_id=origin.catalog_id,
        path=origin.path,
        title=origin.title,
        server_only=origin.server_only,
        active=True,
        copy_of=origin.id,
        copy_change=number,
        copy_used_at=utcnow(),
        extra_frontmatter={},
        **{name: getattr(origin, name) for name in SHARED},
    )
    db.add(copy)
    db.flush()
    catalog = db.get_one(Catalog, origin.catalog_id)
    apply.replace_files(db, copy, catalog, files, None)
    _known_form(db, copy)
    return copy


def _known_form(db: Session, copy: Project) -> None:
    """Take over the form another row was read to have, for the same files."""
    from app.customizer import introspect  # noqa: PLC0415 — avoids a cycle

    if not copy.customize:
        return
    twin = db.scalar(
        select(Project)
        .where(
            Project.customize_rev == introspect.revision(db, copy),
            Project.id != copy.id,
        )
        .limit(1)
    )
    if twin is not None:
        for name in FORM:
            setattr(copy, name, getattr(twin, name))


def _files_of(db: Session, change: ProjectChange) -> dict[str, Entry]:
    """What is left of a change's files; a purge may have taken some."""
    return {
        f.rel_path: Entry.of(f)
        for f in history.change_files(db, change.id)
        if not f.purged
    }


def open_change(db: Session, origin: Project, number: int) -> Project:
    """The project as change ``number`` had it, ready to use. Commits.

    The project itself, when that is the change everybody uses.
    """
    if number == origin.released_change:
        return origin
    copy = _existing(db, origin, number)
    if copy is None:
        history.lock(db, origin)
        copy = _existing(db, origin, number)  # made while waiting
    if copy is None:
        change = history.find(db, origin.id, number)
        if change is None:
            raise ChangeNotFoundError
        copy = _make(db, origin, _files_of(db, change), number)
    now = utcnow()
    if copy.copy_used_at is None or now - copy.copy_used_at > RECENT / 24:
        copy.copy_used_at = now
    db.commit()
    return copy


def _existing(db: Session, origin: Project, number: int) -> Project | None:
    return db.scalar(
        select(Project).where(
            Project.copy_of == origin.id,
            Project.copy_change == number,
            Project.active,
        )
    )


# --------------------------------------------------------------------------
# Writing.
# --------------------------------------------------------------------------


def begin(db: Session, project: Project, base: int | None = None) -> Project:
    """A row to alter, holding the latest change. No commit.

    The project itself where a repository owns its text: there is no
    change to make, and what is written is seen at once, as ever.
    ``base``, or a working copy given, says which change the caller was
    looking at; if it is not the latest any more, nothing is altered.
    """
    from app.projects.service import is_editable  # noqa: PLC0415 — avoids a cycle

    if not is_editable(db, project):
        return project
    origin = origin_of(db, project)
    head = history.lock(db, origin) or 0
    if project.copy_of is not None and base is None:
        base = project.copy_change
    if base is not None and base != head:
        raise OutOfDateError(head)
    change = history.find(db, origin.id, head) if head else None
    return _make(db, origin, _files_of(db, change) if change else {}, None)


def finish(  # noqa: PLR0913 — what is said of the change
    db: Session,
    work: Project,
    event: ChangeEvent,
    *,
    user_id: uuid.UUID | None,
    channel: ActionChannel,
    restored_from: int | None = None,
) -> Project:
    """Write down what ``begin``'s row became, as the next change. No commit.

    The working copy of that change; or of the latest, when nothing was
    different after all.
    """
    if work.copy_of is None:
        return work
    origin = origin_of(db, work)
    change = history.record(
        db,
        origin,
        event,
        [Entry.of(f) for f in history.current_files(db, work.id)],
        user_id=user_id,
        channel=channel,
        restored_from=restored_from,
    )
    if change is None:
        head = origin.head or 0
        drop(db, work)
        return open_change(db, origin, head)
    work.copy_change = change.number
    show_unreleased(origin, work)
    db.flush()
    return work


def show_unreleased(origin: Project, copy: Project) -> None:
    """Let a project nobody released be told from its name and picture."""
    if origin.released_change is not None:
        return
    for name in (
        "title",
        "description",
        "tags",
        "capabilities",
        "declared_date",
        "has_readme",
    ):
        setattr(origin, name, getattr(copy, name))
    origin.cover_file_id = copy.cover_file_id
    origin.content_updated_at = utcnow()


# --------------------------------------------------------------------------
# What was made from them, and letting them go.
# --------------------------------------------------------------------------


def seen_from(db: Session, project: Project) -> list[uuid.UUID]:
    """The rows whose generated files and slices a project shows.

    Its own, and those of the changes up to the one it is at: what was
    tried on the way to a release comes along with it.
    """
    at = project.shown_change
    ids = [project.origin_id]
    if at is not None:
        ids += db.scalars(
            select(Project.id).where(
                Project.copy_of == project.origin_id, Project.copy_change <= at
            )
        )
    if project.id not in ids:
        ids.append(project.id)
    return ids


def family(db: Session, project: Project) -> list[uuid.UUID]:
    """The project and every working copy of it."""
    copies = db.scalars(select(Project.id).where(Project.copy_of == project.origin_id))
    return [project.origin_id, *copies]


def drop(db: Session, copy: Project) -> None:
    """Delete a copy nothing hangs from, for real: it can be made again."""
    files = select(ProjectFile.id).where(ProjectFile.project_id == copy.id)
    db.execute(
        update(Project)
        .where(Project.cover_file_id.in_(files))
        .values(cover_file_id=None)
        .execution_options(synchronize_session="fetch")
    )
    db.execute(delete(SliceSummary).where(SliceSummary.project_file_id.in_(files)))
    db.execute(
        delete(ProjectComponent).where(ProjectComponent.parent_project_id == copy.id)
    )
    db.execute(delete(ProjectFile).where(ProjectFile.project_id == copy.id))
    db.expire_all()
    db.delete(db.get_one(Project, copy.id))
    db.flush()


def drop_unused(db: Session, now: dt.datetime | None = None) -> int:
    """Drop copies nobody opened for a month and nothing was made from. Commits."""
    from app.printers.models import PrintJob  # noqa: PLC0415 — avoids a cycle
    from app.slicing.models import SliceJob  # noqa: PLC0415

    stale = db.scalars(
        select(Project).where(
            Project.copy_of.is_not(None),
            Project.copy_used_at < (now or utcnow()) - UNUSED,
            ~exists().where(SliceJob.project_id == Project.id),
            ~exists().where(CustomizerRun.project_id == Project.id),
            ~exists().where(PrintJob.project_id == Project.id),
            ~exists().where(Upload.project_id == Project.id),
        )
    ).all()
    for copy in stale:
        origin = db.get(Project, copy.copy_of)
        # The picture an unreleased project is told by is in its latest.
        if (
            origin is not None
            and origin.active
            and origin.released_change is None
            and origin.head == copy.copy_change
        ):
            continue
        drop(db, copy)
    db.commit()
    return len(stale)
