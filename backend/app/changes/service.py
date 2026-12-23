"""Reading a project's history and going back in it (FR-328 to FR-330)."""

import difflib
import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit
from app.catalogs.exceptions import CatalogNotFoundError
from app.catalogs.models import Catalog
from app.changes import copies, history, releases
from app.changes.exceptions import (
    ChangeNotFoundError,
    ChangePurgedError,
)
from app.changes.history import Entry
from app.changes.models import (
    ChangeEvent,
    ProjectChange,
    ProjectChangeFile,
    ProjectRelease,
)
from app.changes.schemas import (
    ChangeDetail,
    ChangeEdit,
    ChangeFileOut,
    ChangeOut,
    ChangePage,
    Comparison,
    Differences,
    FileDifference,
    Neighbour,
    Opened,
    Released,
    ReleaseIn,
    ReleaseOut,
    ReleasePreview,
    ReleasesOut,
    Renamed,
    RestoreIn,
)
from app.customizer import rundir
from app.dependencies import CallerInfo
from app.imports.kinds import FileKind
from app.permissions import require_member
from app.projects.editing import ProjectIsReadOnlyError
from app.projects.exceptions import ProjectNotFoundError
from app.projects.models import Project
from app.projects.service import is_editable
from app.users.models import User

TEXT = {FileKind.SCRIPT, FileKind.DOC}
DIFF_BYTES = 512 * 1024


def owned_project(
    db: Session, caller: CallerInfo, project_id: uuid.UUID
) -> tuple[Project, Catalog]:
    """A project with changes, of one of the caller's catalogs.

    The project itself, given a working copy of it too.
    """
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise ProjectNotFoundError
    try:
        catalog, _role = require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectNotFoundError from exc
    project = copies.origin_of(db, project)
    if not is_editable(db, project):
        raise ProjectIsReadOnlyError
    return project, catalog


def _change(db: Session, project: Project, number: int) -> ProjectChange:
    found = history.find(db, project.id, number)
    if found is None:
        raise ChangeNotFoundError
    return found


def differences(
    before: Iterable[ProjectChangeFile], after: Iterable[ProjectChangeFile]
) -> Differences:
    """What turned one list of files into the other."""
    old = {f.rel_path: f for f in before}
    new = {f.rel_path: f for f in after}
    renamed = [
        Renamed(from_path=f.renamed_from, to_path=f.rel_path)
        for f in new.values()
        if f.renamed_from in old and f.renamed_from not in new and f.rel_path not in old
    ]
    gone = {r.from_path for r in renamed}
    came = {r.to_path for r in renamed}
    return Differences(
        added=sorted(new.keys() - old.keys() - came),
        # A file renamed and edited at once is both.
        changed=sorted(
            [p for p in new.keys() & old.keys() if _differ(old[p], new[p])]
            + [r.to_path for r in renamed if _differ(old[r.from_path], new[r.to_path])]
        ),
        renamed=sorted(renamed, key=lambda r: r.to_path),
        removed=sorted(old.keys() - new.keys() - gone),
    )


def _differ(a: ProjectChangeFile, b: ProjectChangeFile) -> bool:
    return a.content_hash != b.content_hash


def _files_of(
    db: Session, changes: Sequence[ProjectChange]
) -> dict[uuid.UUID, list[ProjectChangeFile]]:
    out: dict[uuid.UUID, list[ProjectChangeFile]] = {v.id: [] for v in changes}
    for f in db.scalars(
        select(ProjectChangeFile).where(ProjectChangeFile.change_id.in_(out))
    ):
        out[f.change_id].append(f)
    return out


def _authors(db: Session, changes: Iterable[ProjectChange]) -> dict[uuid.UUID, str]:
    ids = {v.author_user_id for v in changes if v.author_user_id}
    return {
        u.id: u.display_name or u.username
        for u in db.scalars(select(User).where(User.id.in_(ids)))
    }


def _releases(db: Session, project_id: uuid.UUID) -> dict[int, list[int]]:
    """The releases each change is, the latest first."""
    out: dict[int, list[int]] = {}
    for r in db.scalars(
        select(ProjectRelease)
        .where(ProjectRelease.project_id == project_id)
        .order_by(ProjectRelease.number.desc())
    ):
        out.setdefault(r.change, []).append(r.number)
    return out


def _out(
    v: ProjectChange,
    files: list[ProjectChangeFile],
    before: list[ProjectChangeFile],
    authors: dict[uuid.UUID, str],
    released: dict[int, list[int]],
) -> ChangeOut:
    return ChangeOut(
        releases=released.get(v.number, []),
        number=v.number,
        path=v.path,
        event=v.event,
        message=v.message,
        author=authors.get(v.author_user_id) if v.author_user_id else None,
        channel=v.channel.value,
        restored_from=v.restored_from,
        kept=v.kept,
        purged_at=v.purged_at,
        created_at=v.created_at,
        files=len(files),
        size_bytes=sum(f.size_bytes for f in files),
        differences=differences(before, files),
    )


def list_changes(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, limit: int, offset: int
) -> ChangePage:
    """The history, the latest first. Member."""
    project, _catalog = owned_project(db, caller, project_id)
    # One more than asked for: the last one shown is compared with it.
    rows = db.scalars(
        select(ProjectChange)
        .where(ProjectChange.project_id == project.id)
        .order_by(ProjectChange.number.desc())
        .limit(limit + 1)
        .offset(offset)
    ).all()
    files, authors = _files_of(db, rows), _authors(db, rows)
    released = _releases(db, project.id)
    return ChangePage(
        items=[
            _out(
                v,
                files[v.id],
                files[rows[i + 1].id] if i + 1 < len(rows) else [],
                authors,
                released,
            )
            for i, v in enumerate(rows[:limit])
        ],
        total=db.scalar(
            select(func.count()).where(ProjectChange.project_id == project.id)
        )
        or 0,
        head=project.head or 0,
        released_change=project.released_change,
        release=project.release,
    )


def _detail(db: Session, project: Project, v: ProjectChange) -> ChangeDetail:
    before = history.find(db, project.id, v.number - 1)
    files = history.change_files(db, v.id)
    shown = _out(
        v,
        files,
        history.change_files(db, before.id) if before else [],
        _authors(db, [v]),
        _releases(db, project.id),
    )
    return ChangeDetail(
        **shown.model_dump(),
        listing=[
            ChangeFileOut(
                path=f.rel_path,
                kind=f.kind,
                is_output=f.is_output,
                size_bytes=f.size_bytes,
                sha256=f.content_hash,
                renamed_from=f.renamed_from,
                purged=f.purged,
            )
            for f in files
        ],
    )


def get_change(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, number: int
) -> ChangeDetail:
    """One change and its files. Member."""
    project, _catalog = owned_project(db, caller, project_id)
    return _detail(db, project, _change(db, project, number))


def get_file(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, number: int, path: str
) -> ProjectChangeFile:
    """A file as a change had it. Member."""
    project, _catalog = owned_project(db, caller, project_id)
    v = _change(db, project, number)
    f = db.get(ProjectChangeFile, (v.id, path))
    if f is None:
        raise ChangeNotFoundError
    if f.purged:
        raise ChangePurgedError([path])
    return f


def _text(f: ProjectChangeFile) -> list[str] | None:
    with storage.open_blob(f.storage_key) as handle:
        try:
            return handle.read().decode("utf-8").splitlines(keepends=True)
        except UnicodeDecodeError:
            return None


def _difference(
    status: str,
    old: ProjectChangeFile | None,
    new: ProjectChangeFile | None,
    names: tuple[str, str],
) -> FileDifference:
    sides = [f for f in (old, new) if f is not None]
    out = FileDifference.model_validate(
        {
            "path": (new or sides[0]).rel_path,
            "status": status,
            "from_path": old.rel_path if old and status == "renamed" else None,
        }
    )
    if any(f.kind not in TEXT for f in sides):
        out.reason = "binary"
    elif any(f.purged for f in sides):
        out.reason = "purged"
    elif any(f.size_bytes > DIFF_BYTES for f in sides):
        out.reason = "large"
    else:
        a, b = (_text(f) if f else [] for f in (old, new))
        if a is None or b is None:
            out.reason = "binary"
        else:
            lines = difflib.unified_diff(a, b, *names)
            # A last line without its newline would swallow the next.
            out.diff = "".join(
                x if x.endswith("\n") else f"{x}\n\\ No newline at end of file\n"
                for x in lines
            )
    return out


def compare(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, number: int, to: int
) -> Comparison:
    """What changed from change ``number`` to change ``to``. Member."""
    project, _catalog = owned_project(db, caller, project_id)
    old = {
        f.rel_path: f for f in history.change_files(db, _change(db, project, number).id)
    }
    new = {f.rel_path: f for f in history.change_files(db, _change(db, project, to).id)}
    # A rename is stored by the change that made it; further apart it is
    # told by the content.
    seen = differences(old.values(), new.values())
    by_hash = {old[p].content_hash: p for p in seen.removed}
    for path in list(seen.added):
        was = by_hash.pop(new[path].content_hash, None)
        if was is not None:
            seen.added.remove(path)
            seen.removed.remove(was)
            seen.renamed.append(Renamed(from_path=was, to_path=path))
    names = (f"#{number}", f"#{to}")
    moved = {r.to_path for r in seen.renamed}
    out = [_difference("added", None, new[p], names) for p in seen.added]
    out += [
        _difference("changed", old[p], new[p], names)
        for p in seen.changed
        if p not in moved
    ]
    out += [
        _difference("renamed", old[r.from_path], new[r.to_path], names)
        for r in seen.renamed
    ]
    out += [_difference("removed", old[p], None, names) for p in seen.removed]
    return Comparison(
        from_change=number, to_change=to, files=sorted(out, key=lambda d: d.path)
    )


def edit(
    db: Session,
    caller: CallerInfo,
    project_id: uuid.UUID,
    number: int,
    body: ChangeEdit,
) -> ChangeDetail:
    """Describe a change again, or mark it to be kept (FR-330). Member."""
    project, catalog = owned_project(db, caller, project_id)
    v = _change(db, project, number)
    if body.message is not None:
        v.message = body.message
    if body.kept is not None:
        v.kept = body.kept
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="CHANGE_EDITED",
        target_type="project",
        target_id=project.id,
        details={"path": project.path, "change": number, "kept": v.kept},
    )
    db.commit()
    return _detail(db, project, v)


def restore(
    db: Session,
    caller: CallerInfo,
    project_id: uuid.UUID,
    number: int,
    body: RestoreIn,
) -> ChangeDetail:
    """Make a change out of an old one, or of some of its files (FR-329).

    On top of the latest, and as any other: nobody gets it until released.
    """
    project, catalog = owned_project(db, caller, project_id)
    v = _change(db, project, number)
    head = history.lock(db, project) or 0
    then = {f.rel_path: f for f in history.change_files(db, v.id)}
    if body.paths is not None:
        if set(body.paths) - then.keys():
            raise ChangeNotFoundError
        chosen = {p: then[p] for p in body.paths}
        wanted = {
            f.rel_path: Entry.of(f)
            for f in history.change_files(db, _change(db, project, head).id)
        }
    else:
        chosen, wanted = then, {}
    if purged := sorted(p for p, f in chosen.items() if f.purged):
        raise ChangePurgedError(purged)
    wanted |= {p: Entry.of(f) for p, f in chosen.items()}
    made = history.record(
        db,
        project,
        ChangeEvent.RESTORE if body.paths is None else ChangeEvent.RESTORE_FILE,
        wanted.values(),
        user_id=caller.user.id,
        channel=caller.channel,
        restored_from=number,
    )
    if made is not None:
        audit.record(
            db,
            actor_user_id=caller.user.id,
            channel=caller.channel,
            catalog_id=catalog.id,
            action="PROJECT_RESTORED",
            target_type="project",
            target_id=project.id,
            details={"path": project.path, "from": number, "change": made.number},
        )
        keep_shown(db, project, made.number)
    db.commit()
    return _detail(db, project, made or _change(db, project, head))


def keep_shown(db: Session, project: Project, number: int) -> None:
    """Tell a project nobody released from what its latest change says."""
    if project.released_change is None:
        copies.show_unreleased(project, copies.open_change(db, project, number))


def open_change(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, number: int
) -> Opened:
    """The project as a change had it, to use in full (FR-341). Member."""
    project, _catalog = owned_project(db, caller, project_id)
    opened = copies.open_change(db, project, number)
    return Opened(project_id=opened.id, change=number)


# --------------------------------------------------------------------------
# Releases.
# --------------------------------------------------------------------------


def list_releases(
    db: Session, caller: CallerInfo, project_id: uuid.UUID
) -> list[ReleaseOut]:
    """A project's releases, the latest first. Member."""
    project, _catalog = owned_project(db, caller, project_id)
    rows = db.scalars(
        select(ProjectRelease)
        .where(ProjectRelease.project_id == project.id)
        .order_by(ProjectRelease.number.desc())
    ).all()
    ids = {r.author_user_id for r in rows if r.author_user_id}
    names = {
        u.id: u.display_name or u.username
        for u in db.scalars(select(User).where(User.id.in_(ids)))
    }
    return [
        ReleaseOut(
            number=r.number,
            change=r.change,
            notes=r.notes,
            author=names.get(r.author_user_id) if r.author_user_id else None,
            channel=r.channel.value,
            created_at=r.created_at,
        )
        for r in rows
    ]


def preview_release(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, number: int | None
) -> ReleasePreview:
    """What releasing would bring to everybody. Member (FR-342)."""
    project, _catalog = owned_project(db, caller, project_id)
    number = number or project.head or 0
    _change(db, project, number)
    page = list_changes(db, caller, project_id, 200, 0)
    since = project.released_change or 0
    low, high = sorted((since, number))
    opened = copies.open_change(db, project, number)
    return ReleasePreview(
        release=(project.release or 0) + 1,
        change=number,
        changes=[c for c in page.items if low < c.number <= high],
        unreleased_neighbours=[
            Neighbour(
                project_id=p.id,
                path=p.path,
                head=p.head or 0,
                released_change=p.released_change,
            )
            for p in rundir.neighbours(db, opened)
            if p.head is not None and p.head != p.released_change
        ],
    )


def release(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: ReleaseIn
) -> ReleasesOut:
    """Release one project or several, all or none. Member (FR-342)."""
    require_member(db, catalog_id, caller.user)
    try:
        out = _release_all(db, caller, catalog_id, body)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return ReleasesOut(released=sorted(out, key=lambda r: r.path))


def _release_all(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: ReleaseIn
) -> list[Released]:
    out: list[Released] = []
    # Always in the same order, so two at once wait instead of blocking.
    for item in sorted(body.projects, key=lambda i: str(i.project_id)):
        project, _catalog = owned_project(db, caller, item.project_id)
        if project.catalog_id != catalog_id:
            raise ProjectNotFoundError
        made = releases.release(
            db,
            project,
            item.change,
            body.notes,
            user_id=caller.user.id,
            channel=caller.channel,
        )
        out.append(
            Released(
                project_id=project.id,
                path=project.path,
                release=made.number,
                change=made.change,
            )
        )
    return out
