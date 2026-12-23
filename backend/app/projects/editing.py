"""Projects the server owns: create, edit, move, delete (FR-293, FR-055).

A server-only project in a GitHub-backed catalog, or any project of a
hosted catalog. Its README is a stored ``README.md`` like any other
file; editing writes a new one and re-reads it with the importer's own
parser (:func:`rederive`), so nothing here derives a field differently
from a sync.
"""

import uuid

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit_log
from app.catalogs.exceptions import CatalogNotFoundError
from app.catalogs.models import Catalog, SourceType
from app.changes import copies
from app.changes.models import ChangeEvent
from app.dependencies import CallerInfo
from app.exceptions import AppExceptionError
from app.imports import frontmatter
from app.imports.derive import description_from_body, title_from_name
from app.imports.kinds import FileKind
from app.imports.patterns import is_excluded, matches_pattern
from app.models import utcnow
from app.permissions import require_member
from app.projects import components, readme as readme_text
from app.projects.derived import apply_readme, refresh_from_files
from app.projects.exceptions import ProjectNotFoundError
from app.projects.models import FileOrigin, Project, ProjectFile, ProjectPathHistory
from app.projects.schemas import ProjectCreate, ProjectMove, Readme, ReadmeFields
from app.projects.service import is_editable
from app.sources.sync import refresh_counters

README = "README.md"
README_MAX_BYTES = 1_000_000


class ProjectIsReadOnlyError(AppExceptionError):
    """Its text comes from the repository (FR-043)."""

    def __init__(self) -> None:
        super().__init__(
            "PROJECT_IS_READ_ONLY",
            "This project comes from the repository: edit it there and sync.",
            status_code=409,
        )


class InvalidProjectPathError(AppExceptionError):
    """Not a usable folder path."""

    def __init__(self, path: str, reason: str) -> None:
        super().__init__(
            "INVALID_PROJECT_PATH",
            f"'{path}' cannot be a project: {reason}",
            status_code=422,
            details={"path": path, "reason": reason},
        )


class ProjectPathTakenError(AppExceptionError):
    """Another project is at that path, or inside it, or around it."""

    def __init__(self, path: str, other: str) -> None:
        super().__init__(
            "PROJECT_PATH_TAKEN",
            f"'{path}' collides with the project at '{other}'.",
            status_code=409,
            details={"path": path, "conflicts_with": other},
        )


class InvalidFrontmatterError(AppExceptionError):
    """The "other fields" YAML could not be used."""

    def __init__(self, message: str) -> None:
        super().__init__("INVALID_FRONTMATTER", message, status_code=422)


# --------------------------------------------------------------------------
# Lookups.
# --------------------------------------------------------------------------


def _member_project(
    db: Session, caller: CallerInfo, project_id: uuid.UUID
) -> tuple[Project, Catalog]:
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise ProjectNotFoundError
    try:
        catalog, _role = require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectNotFoundError from exc
    return project, catalog


def _editable_project(
    db: Session, caller: CallerInfo, project_id: uuid.UUID
) -> tuple[Project, Catalog]:
    project, catalog = _member_project(db, caller, project_id)
    if not is_editable(db, project):
        raise ProjectIsReadOnlyError
    return project, catalog


def _readme_file(db: Session, project: Project) -> ProjectFile | None:
    return db.scalar(
        select(ProjectFile).where(
            ProjectFile.project_id == project.id,
            ProjectFile.active,
            ProjectFile.rel_path == README,
        )
    )


# --------------------------------------------------------------------------
# Paths.
# --------------------------------------------------------------------------


def clean_path(catalog: Catalog, path: str) -> str:
    """A project path the walker would also produce, or an error."""
    from app.uploads.exceptions import InvalidUploadPathError  # noqa: PLC0415
    from app.uploads.service import clean_dir  # noqa: PLC0415 — avoids a cycle

    try:
        clean = clean_dir(path)
    except InvalidUploadPathError as exc:
        raise InvalidProjectPathError(path, "use letters, digits, - and _") from exc
    if not clean:
        raise InvalidProjectPathError(path, "the path is empty")
    parts = clean.split("/")
    for i, name in enumerate(parts):
        rel = "/".join(parts[: i + 1])
        if is_excluded(name, rel, catalog.exclude) or matches_pattern(
            name, rel, catalog.output_dirs
        ):
            raise InvalidProjectPathError(
                path, f"'{name}' is a folder the catalog ignores or treats as output"
            )
    return clean


def check_free(
    db: Session, catalog: Catalog, path: str, moving: uuid.UUID | None = None
) -> None:
    """No project at the path, inside it, or containing it (the invariant)."""
    ancestors = ["/".join(path.split("/")[:i]) for i in range(1, path.count("/") + 1)]
    query = select(Project.path).where(
        Project.catalog_id == catalog.id,
        Project.listed(),
        or_(
            Project.path == path,
            Project.path.in_(ancestors),
            Project.path.startswith(path + "/", autoescape=True),
        ),
    )
    if moving is not None:
        query = query.where(Project.id != moving)
    other = db.scalar(query.limit(1))
    if other is not None:
        raise ProjectPathTakenError(path, other)


# --------------------------------------------------------------------------
# Deriving from the stored README.
# --------------------------------------------------------------------------


def rederive(db: Session, project: Project) -> None:
    """Re-read the project's README.md into its columns, as a sync would."""
    f = _readme_file(db, project)
    yaml_text, body, warnings = None, "", []
    if f is not None:
        if f.size_bytes > README_MAX_BYTES:
            warnings.append("README.md is over 1 MB and was not read.")
        else:
            with storage.open_blob(f.storage_key) as handle:
                raw = handle.read().decode("utf-8", errors="replace")
            yaml_text, body = frontmatter.split(raw)
    meta = frontmatter.parse(yaml_text)
    warnings.extend(meta.warnings)
    apply_readme(
        project,
        title=meta.title or title_from_name(project.path.rsplit("/", 1)[-1]),
        description=meta.description or description_from_body(body),
        body=body,
        has_readme=f is not None,
        meta=meta,
        warnings=warnings,
    )
    if meta.cover:  # a declared cover wins (FR-066)
        cover = db.scalar(
            select(ProjectFile.id).where(
                ProjectFile.project_id == project.id,
                ProjectFile.active,
                ProjectFile.rel_path == meta.cover,
                ProjectFile.kind == FileKind.IMAGE,
            )
        )
        if cover is not None:
            project.cover_file_id = cover
    db.flush()
    components.bind(db, project)
    refresh_from_files(db, project)


def write_readme(db: Session, project: Project, text: str, user_id: uuid.UUID) -> None:
    """Store ``text`` as the project's README.md and re-derive. No commit."""
    data = text.encode()
    sha, key = storage.save_bytes(data, project.catalog_id)
    f = _readme_file(db, project)
    if f is None:
        db.add(
            ProjectFile(
                project_id=project.id,
                rel_path=README,
                kind=FileKind.DOC,
                is_output=False,
                size_bytes=len(data),
                content_hash=sha,
                storage_key=key,
                origin=FileOrigin.UPLOAD,
                uploaded_by_user_id=user_id,
            )
        )
    else:
        f.size_bytes, f.content_hash, f.storage_key = len(data), sha, key
        f.origin, f.uploaded_by_user_id = FileOrigin.UPLOAD, user_id
    db.flush()
    rederive(db, project)


# --------------------------------------------------------------------------
# The operations.
# --------------------------------------------------------------------------


def create_project(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: ProjectCreate
) -> Project:
    """A new project the server owns. Member."""
    catalog, _role = require_member(db, catalog_id, caller.user)
    path = clean_path(catalog, body.path)
    check_free(db, catalog, path)
    title = (body.title or "").strip() or title_from_name(path.rsplit("/", 1)[-1])
    project = Project(
        catalog_id=catalog.id,
        path=path,
        title=title,
        server_only=catalog.source_type is SourceType.GITHUB,
    )
    db.add(project)
    db.flush()
    # Nobody else sees it until it is released (FR-340).
    work = copies.begin(db, project)
    write_readme(
        db,
        work,
        readme_text.join_readme({"title": title}, "", ""),
        caller.user.id,
    )
    made = copies.finish(
        db,
        work,
        ChangeEvent.CREATE,
        user_id=caller.user.id,
        channel=caller.channel,
    )
    refresh_counters(db, catalog)
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="PROJECT_CREATED",
        target_type="project",
        target_id=project.id,
        details={"path": path, "server_only": project.server_only},
    )
    db.commit()
    return made


def get_readme(db: Session, caller: CallerInfo, project_id: uuid.UUID) -> Readme:
    """The README in the editor's three parts. Member, editable projects.

    The latest change's, whichever is looked at: editing goes on from there.
    """
    project, _catalog = _editable_project(db, caller, project_id)
    origin = copies.origin_of(db, project)
    if origin.head:
        project = copies.open_change(db, origin, origin.head)
    f = _readme_file(db, project)
    text = ""
    if f is not None and f.size_bytes <= README_MAX_BYTES:
        with storage.open_blob(f.storage_key) as handle:
            text = handle.read().decode("utf-8", errors="replace")
    fields, other, body = readme_text.split_readme(text)
    return Readme(
        fields=ReadmeFields.model_validate(fields),
        other_yaml=other,
        body=body,
        change=project.shown_change,
    )


def save_readme(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, body: Readme
) -> Project:
    """Write the README from the editor's parts. Member, editable projects."""
    project, catalog = _editable_project(db, caller, project_id)
    fields = body.fields.model_dump()
    fields["date"] = body.fields.date.isoformat() if body.fields.date else None
    try:
        text = readme_text.join_readme(fields, body.other_yaml, body.body)
    except readme_text.FrontmatterError as exc:
        raise InvalidFrontmatterError(str(exc)) from exc
    work = copies.begin(db, project, body.change)
    write_readme(db, work, text, caller.user.id)
    made = copies.finish(
        db,
        work,
        ChangeEvent.README,
        user_id=caller.user.id,
        channel=caller.channel,
    )
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="PROJECT_EDITED",
        target_type="project",
        target_id=made.origin_id,
        details={"path": made.path, "change": made.shown_change},
    )
    db.commit()
    return made


def move_project(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, body: ProjectMove
) -> Project:
    """Rename or move; the old path redirects (FR-062). Editable projects.

    Where a project is belongs to no change: it moves at once, for all.
    """
    project, catalog = _editable_project(db, caller, project_id)
    project = copies.origin_of(db, project)
    path = clean_path(catalog, body.path)
    if path == project.path:
        return project
    check_free(db, catalog, path, moving=project.id)
    previous = project.path
    db.add(
        ProjectPathHistory(project_id=project.id, catalog_id=catalog.id, path=previous)
    )
    project.path = path
    project.content_updated_at = utcnow()
    released = project.head is None or project.released_change is not None
    if released and not (project.has_readme and _title_declared(db, project)):
        rederive(db, project)  # a title derived from the folder name follows it
    db.execute(update(Project).where(Project.copy_of == project.id).values(path=path))
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="PROJECT_MOVED",
        target_type="project",
        target_id=project.id,
        details={"from": previous, "to": path},
    )
    db.commit()
    return project


def _title_declared(db: Session, project: Project) -> bool:
    f = _readme_file(db, project)
    if f is None:
        return False
    with storage.open_blob(f.storage_key) as handle:
        yaml_text, _body = frontmatter.split(handle.read().decode("utf-8", "replace"))
    return frontmatter.parse(yaml_text).title is not None


def delete_project(db: Session, caller: CallerInfo, project_id: uuid.UUID) -> None:
    """Remove a project the server owns. Its files stay stored (NFR-018)."""
    project, catalog = _editable_project(db, caller, project_id)
    project = copies.origin_of(db, project)
    project.active = False
    db.execute(
        update(Project).where(Project.copy_of == project.id).values(active=False)
    )
    db.flush()
    refresh_counters(db, catalog)
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="PROJECT_DELETED",
        target_type="project",
        target_id=project.id,
        details={"path": project.path},
    )
    db.commit()


def archive_project(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, *, archived: bool
) -> None:
    """Hide a project from the grid, or show it again (FR-325).

    Any member, any project: it is about this site and not the project's
    text, so a repository's can be put away too, and a sync keeps it so.
    """
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise ProjectNotFoundError
    try:
        require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectNotFoundError from exc
    project = copies.origin_of(db, project)
    if archived == (project.archived_at is not None):
        return
    project.archived_at = utcnow() if archived else None
    copies.share(db, project)
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=project.catalog_id,
        action="PROJECT_ARCHIVED" if archived else "PROJECT_UNARCHIVED",
        target_type="project",
        target_id=project.id,
        details={"path": project.path},
    )
    db.commit()
