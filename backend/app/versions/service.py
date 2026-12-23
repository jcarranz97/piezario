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
from app.dependencies import CallerInfo
from app.imports.kinds import FileKind
from app.permissions import require_member
from app.projects.editing import ProjectIsReadOnlyError
from app.projects.exceptions import ProjectNotFoundError
from app.projects.models import Project
from app.projects.service import is_editable
from app.users.models import User
from app.versions import apply, history
from app.versions.exceptions import (
    VersionNotFoundError,
    VersionPurgedError,
)
from app.versions.models import ProjectVersion, ProjectVersionFile, VersionEvent
from app.versions.schemas import (
    Changes,
    Comparison,
    FileDifference,
    Renamed,
    RestoreIn,
    VersionDetail,
    VersionEdit,
    VersionFileOut,
    VersionOut,
    VersionPage,
)

TEXT = {FileKind.SCRIPT, FileKind.DOC}
DIFF_BYTES = 512 * 1024


def owned_project(
    db: Session, caller: CallerInfo, project_id: uuid.UUID
) -> tuple[Project, Catalog]:
    """A project with versions, of one of the caller's catalogs."""
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise ProjectNotFoundError
    try:
        catalog, _role = require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectNotFoundError from exc
    if not is_editable(db, project):
        raise ProjectIsReadOnlyError
    return project, catalog


def _version(db: Session, project: Project, number: int) -> ProjectVersion:
    found = history.find(db, project.id, number)
    if found is None:
        raise VersionNotFoundError
    return found


def changes(
    before: Iterable[ProjectVersionFile], after: Iterable[ProjectVersionFile]
) -> Changes:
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
    return Changes(
        added=sorted(new.keys() - old.keys() - came),
        # A file renamed and edited at once is both.
        changed=sorted(
            [p for p in new.keys() & old.keys() if _differ(old[p], new[p])]
            + [r.to_path for r in renamed if _differ(old[r.from_path], new[r.to_path])]
        ),
        renamed=sorted(renamed, key=lambda r: r.to_path),
        removed=sorted(old.keys() - new.keys() - gone),
    )


def _differ(a: ProjectVersionFile, b: ProjectVersionFile) -> bool:
    return a.content_hash != b.content_hash


def _files_of(
    db: Session, versions: Sequence[ProjectVersion]
) -> dict[uuid.UUID, list[ProjectVersionFile]]:
    out: dict[uuid.UUID, list[ProjectVersionFile]] = {v.id: [] for v in versions}
    for f in db.scalars(
        select(ProjectVersionFile).where(ProjectVersionFile.version_id.in_(out))
    ):
        out[f.version_id].append(f)
    return out


def _authors(db: Session, versions: Iterable[ProjectVersion]) -> dict[uuid.UUID, str]:
    ids = {v.author_user_id for v in versions if v.author_user_id}
    return {
        u.id: u.display_name or u.username
        for u in db.scalars(select(User).where(User.id.in_(ids)))
    }


def _out(
    v: ProjectVersion,
    files: list[ProjectVersionFile],
    before: list[ProjectVersionFile],
    authors: dict[uuid.UUID, str],
) -> VersionOut:
    return VersionOut(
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
        changes=changes(before, files),
    )


def list_versions(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, limit: int, offset: int
) -> VersionPage:
    """The history, the latest first. Member."""
    project, _catalog = owned_project(db, caller, project_id)
    # One more than asked for: the last one shown is compared with it.
    rows = db.scalars(
        select(ProjectVersion)
        .where(ProjectVersion.project_id == project.id)
        .order_by(ProjectVersion.number.desc())
        .limit(limit + 1)
        .offset(offset)
    ).all()
    files, authors = _files_of(db, rows), _authors(db, rows)
    return VersionPage(
        items=[
            _out(
                v,
                files[v.id],
                files[rows[i + 1].id] if i + 1 < len(rows) else [],
                authors,
            )
            for i, v in enumerate(rows[:limit])
        ],
        total=db.scalar(
            select(func.count()).where(ProjectVersion.project_id == project.id)
        )
        or 0,
        current=project.version or 0,
    )


def _detail(db: Session, project: Project, v: ProjectVersion) -> VersionDetail:
    before = history.find(db, project.id, v.number - 1)
    files = history.version_files(db, v.id)
    shown = _out(
        v,
        files,
        history.version_files(db, before.id) if before else [],
        _authors(db, [v]),
    )
    return VersionDetail(
        **shown.model_dump(),
        listing=[
            VersionFileOut(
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


def get_version(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, number: int
) -> VersionDetail:
    """One version and its files. Member."""
    project, _catalog = owned_project(db, caller, project_id)
    return _detail(db, project, _version(db, project, number))


def get_file(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, number: int, path: str
) -> ProjectVersionFile:
    """A file as a version had it. Member."""
    project, _catalog = owned_project(db, caller, project_id)
    v = _version(db, project, number)
    f = db.get(ProjectVersionFile, (v.id, path))
    if f is None:
        raise VersionNotFoundError
    if f.purged:
        raise VersionPurgedError([path])
    return f


def _text(f: ProjectVersionFile) -> list[str] | None:
    with storage.open_blob(f.storage_key) as handle:
        try:
            return handle.read().decode("utf-8").splitlines(keepends=True)
        except UnicodeDecodeError:
            return None


def _difference(
    status: str,
    old: ProjectVersionFile | None,
    new: ProjectVersionFile | None,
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
    """What changed from version ``number`` to version ``to``. Member."""
    project, _catalog = owned_project(db, caller, project_id)
    old = {
        f.rel_path: f
        for f in history.version_files(db, _version(db, project, number).id)
    }
    new = {
        f.rel_path: f for f in history.version_files(db, _version(db, project, to).id)
    }
    # A rename is stored by the version that made it; further apart it is
    # told by the content.
    seen = changes(old.values(), new.values())
    by_hash = {old[p].content_hash: p for p in seen.removed}
    for path in list(seen.added):
        was = by_hash.pop(new[path].content_hash, None)
        if was is not None:
            seen.added.remove(path)
            seen.removed.remove(was)
            seen.renamed.append(Renamed(from_path=was, to_path=path))
    names = (f"v{number}", f"v{to}")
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
        from_version=number, to_version=to, files=sorted(out, key=lambda d: d.path)
    )


def edit(
    db: Session,
    caller: CallerInfo,
    project_id: uuid.UUID,
    number: int,
    body: VersionEdit,
) -> VersionDetail:
    """Describe a version again, or mark it to be kept (FR-330). Member."""
    project, catalog = owned_project(db, caller, project_id)
    v = _version(db, project, number)
    if body.message is not None:
        v.message = body.message
    if body.kept is not None:
        v.kept = body.kept
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="VERSION_EDITED",
        target_type="project",
        target_id=project.id,
        details={"path": project.path, "version": number, "kept": v.kept},
    )
    db.commit()
    return _detail(db, project, v)


def restore(
    db: Session,
    caller: CallerInfo,
    project_id: uuid.UUID,
    number: int,
    body: RestoreIn,
) -> VersionDetail:
    """Make a version out of an old one, or of some of its files (FR-329)."""
    project, catalog = owned_project(db, caller, project_id)
    v = _version(db, project, number)
    history.lock(db, project)
    then = {f.rel_path: f for f in history.version_files(db, v.id)}
    if body.paths is not None:
        if set(body.paths) - then.keys():
            raise VersionNotFoundError
        chosen = {p: then[p] for p in body.paths}
        wanted = {
            f.rel_path: apply.Content.of(f)
            for f in history.current_files(db, project.id)
        }
    else:
        chosen, wanted = then, {}
    if purged := sorted(p for p, f in chosen.items() if f.purged):
        raise VersionPurgedError(purged)
    wanted |= {p: apply.Content.of(f) for p, f in chosen.items()}
    apply.replace_files(db, project, catalog, wanted, caller.user.id)
    made = history.record(
        db,
        project,
        VersionEvent.RESTORE if body.paths is None else VersionEvent.RESTORE_FILE,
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
            details={"path": project.path, "from": number, "version": made.number},
        )
    db.commit()
    return _detail(db, project, made or _version(db, project, project.version or 1))
