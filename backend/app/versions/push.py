"""Pushing a version from a member's computer (FR-332 to FR-335)."""

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit
from app.catalogs.models import Catalog, SourceType
from app.config import settings
from app.dependencies import CallerInfo
from app.models import utcnow
from app.permissions import require_member
from app.projects.editing import (
    ProjectIsReadOnlyError,
    check_free,
    clean_path,
)
from app.projects.exceptions import ProjectNotFoundError
from app.projects.models import FileOrigin, Project, ProjectFile
from app.projects.service import is_editable
from app.uploads import service as uploads
from app.uploads.exceptions import ExtensionNotAllowedError, FileTooLargeError
from app.uploads.models import Upload, UploadStatus
from app.uploads.schemas import UploadOut
from app.versions import apply, history, service
from app.versions.exceptions import (
    ContentMissingError,
    InvalidPushError,
    OutOfDateError,
)
from app.versions.models import VersionEvent
from app.versions.schemas import (
    BlobIn,
    Changes,
    HashesIn,
    HashesOut,
    PushIn,
    PushOut,
    Tree,
    TreeFile,
    TreeProject,
)

UNCLAIMED = dt.timedelta(days=7)


def tree(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> Tree:
    """Every project the server owns, with its files. Member."""
    catalog, _role = require_member(db, catalog_id, caller.user)
    query = select(Project).where(Project.catalog_id == catalog.id, Project.active)
    if catalog.source_type is SourceType.GITHUB:
        query = query.where(Project.server_only)
    projects = {p.id: p for p in db.scalars(query.order_by(Project.path))}
    files: dict[uuid.UUID, list[TreeFile]] = {i: [] for i in projects}
    for f in db.scalars(
        select(ProjectFile)
        .where(
            ProjectFile.project_id.in_(projects),
            ProjectFile.active,
            ProjectFile.origin != FileOrigin.GENERATED,
        )
        .order_by(ProjectFile.rel_path)
    ):
        files[f.project_id].append(
            TreeFile(
                path=f.rel_path,
                sha256=f.content_hash,
                size_bytes=f.size_bytes,
                kind=f.kind,
            )
        )
    return Tree(
        catalog_id=catalog.id,
        slug=catalog.slug,
        name=catalog.name,
        projects=[
            TreeProject(
                id=p.id,
                path=p.path,
                title=p.title,
                version=p.version or 0,
                archived=p.archived_at is not None,
                files=files[p.id],
            )
            for p in projects.values()
        ],
    )


# --------------------------------------------------------------------------
# Bytes, before anything refers to them.
# --------------------------------------------------------------------------


def missing(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: HashesIn
) -> HashesOut:
    """Which contents the catalog lacks (FR-333). Member."""
    catalog, _role = require_member(db, catalog_id, caller.user)
    lacking = sorted(
        h
        for h in set(body.hashes)
        if not storage.exists(storage.blob_key(catalog.id, h))
    )
    # What an earlier attempt sent is wanted again: it must not be cleared
    # between this answer and the push.
    for upload in db.scalars(
        select(Upload).where(
            Upload.catalog_id == catalog.id,
            Upload.project_id.is_(None),
            Upload.status == UploadStatus.DONE,
            Upload.active,
            Upload.sha256.in_(set(body.hashes) - set(lacking)),
        )
    ):
        upload.updated_at = utcnow()
    db.commit()
    return HashesOut(missing=lacking)


def open_blob(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: BlobIn
) -> UploadOut:
    """Announce bytes for a push, or go on with an open upload of them."""
    catalog, _role = require_member(db, catalog_id, caller.user)
    if body.size_bytes > settings.MAX_UPLOAD_FILE_BYTES:
        raise FileTooLargeError(settings.MAX_UPLOAD_FILE_BYTES)
    return uploads.open_for_push(db, caller, catalog, body.sha256, body.size_bytes)


def drop_unclaimed(db: Session, now: dt.datetime | None = None) -> int:
    """Delete bytes sent for a push that never came (FR-333). Commits."""
    from app.slicing.service import referenced  # noqa: PLC0415 — avoids a cycle

    stale = db.scalars(
        select(Upload).where(
            Upload.project_id.is_(None),
            Upload.status == UploadStatus.DONE,
            Upload.active,
            Upload.updated_at < (now or utcnow()) - UNCLAIMED,
        )
    ).all()
    dropped = 0
    for upload in stale:
        upload.active = False
        key = storage.blob_key(upload.catalog_id, upload.sha256 or "")
        if not referenced(db, key):
            storage.delete(key)
            dropped += 1
    db.commit()
    return dropped


# --------------------------------------------------------------------------
# The push.
# --------------------------------------------------------------------------


def _clean(rel_path: str) -> str:
    """A file's path as an upload would keep it, or an error."""
    folder, _, name = rel_path.rpartition("/")
    folder, name = uploads.clean_dir(folder), uploads.clean_filename(name)
    path = f"{folder}/{name}" if folder else name
    if path != rel_path:
        why = f"'{rel_path}' is not a plain path inside the project."
        raise InvalidPushError(why)
    if not uploads.allowed_extension(name) or name.lower().endswith(uploads.ARCHIVE):
        raise ExtensionNotAllowedError(rel_path)
    return path


def _wanted(catalog: Catalog, body: PushIn) -> dict[str, apply.Content]:
    paths = [_clean(f.path) for f in body.files]
    if len(set(paths)) < len(paths):
        why = "The same file is listed twice."
        raise InvalidPushError(why)
    keys = {f.sha256: storage.blob_key(catalog.id, f.sha256) for f in body.files}
    if lost := sorted(h for h, key in keys.items() if not storage.exists(key)):
        raise ContentMissingError(lost)
    return {
        f.path: apply.Content(f.sha256, keys[f.sha256], storage.size(keys[f.sha256]))
        for f in body.files
    }


def _target(db: Session, catalog: Catalog, body: PushIn) -> Project:
    """The project to push to, locked and at the base the push names."""
    if body.project_id is not None:
        project = db.get(Project, body.project_id)
        if project is None or not project.active or project.catalog_id != catalog.id:
            raise ProjectNotFoundError
        if not is_editable(db, project):
            raise ProjectIsReadOnlyError
        current = history.lock(db, project) or 0
        if current != body.base:
            raise OutOfDateError(current)
        return project
    if body.path is None or body.base != 0:
        why = "Name a project, or the path of a new one with base 0."
        raise InvalidPushError(why)
    path = clean_path(catalog, body.path)
    there = db.scalar(
        select(Project).where(
            Project.catalog_id == catalog.id, Project.path == path, Project.active
        )
    )
    if there is not None:
        raise OutOfDateError(there.version or 0)
    check_free(db, catalog, path)
    project = Project(
        catalog_id=catalog.id,
        path=path,
        title=path.rsplit("/", 1)[-1],
        server_only=catalog.source_type is SourceType.GITHUB,
    )
    db.add(project)
    db.flush()
    return project


def push(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: PushIn
) -> PushOut:
    """Make a project's next version, whole or not at all. Member."""
    catalog, _role = require_member(db, catalog_id, caller.user)
    try:
        wanted = _wanted(catalog, body)
        project = _target(db, catalog, body)
        before = history.find(db, project.id, body.base) if body.base else None
        renames = {
            f.path: f.renamed_from for f in body.files if f.renamed_from is not None
        }
        apply.replace_files(db, project, catalog, wanted, caller.user.id, renames)
        made = history.record(
            db,
            project,
            VersionEvent.PUSH,
            user_id=caller.user.id,
            channel=caller.channel,
            message=body.message,
            renames=renames,
        )
        if made is None:
            db.rollback()
            db.refresh(project)
            return PushOut(
                project_id=project.id,
                path=project.path,
                version=project.version or 0,
                created=False,
                changes=Changes(),
            )
        audit.record(
            db,
            actor_user_id=caller.user.id,
            channel=caller.channel,
            catalog_id=catalog.id,
            action="PROJECT_PUSHED",
            target_type="project",
            target_id=project.id,
            details={
                "path": project.path,
                "version": made.number,
                "message": made.message[:200],
            },
        )
        out = PushOut(
            project_id=project.id,
            path=project.path,
            version=made.number,
            created=True,
            changes=service.changes(
                history.version_files(db, before.id) if before else [],
                history.version_files(db, made.id),
            ),
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return out
