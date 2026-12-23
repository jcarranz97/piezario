"""Uploading files into a project (FR-050, FR-054, FR-060).

1. ``create_upload`` checks the name, type and size, and opens a staging
   file. Asking again for the same file resumes the open upload.
2. ``append_chunk`` writes bytes at ``received_bytes`` and nowhere else;
   the last one queues an ``ingest_upload`` job.
3. ``ingest`` — in the worker — unpacks an archive, hashes every file
   into the content-addressed store, and attaches the files to the
   project in one transaction. An uploaded file at a path the repository
   also has wins, exactly as the sync treats it.
"""

import logging
import re
import shutil
import tempfile
import unicodedata
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit_log
from app.audit_log.models import ActionChannel
from app.catalogs.exceptions import CatalogNotFoundError
from app.catalogs.models import Catalog, SourceType
from app.changes import copies
from app.changes.models import ChangeEvent
from app.config import settings
from app.dependencies import CallerInfo
from app.exceptions import AppExceptionError
from app.imports.kinds import FileKind, classify, known_extensions
from app.imports.patterns import matches_pattern
from app.jobs import service as jobs
from app.models import utcnow
from app.permissions import require_member
from app.projects.derived import refresh_from_files
from app.projects.editing import README, rederive
from app.projects.exceptions import ProjectFileNotFoundError, ProjectNotFoundError
from app.projects.models import FileOrigin, Project, ProjectFile
from app.projects.service import is_editable
from app.slices import service as slices
from app.sources.sync import refresh_counters
from app.uploads.archive import unpack
from app.uploads.exceptions import (
    CatalogIsReadOnlyError,
    ExtensionNotAllowedError,
    FileTooLargeError,
    InvalidUploadPathError,
    UploadCorruptedError,
    UploadNotFoundError,
    UploadNotReceivingError,
    UploadOffsetMismatchError,
)
from app.uploads.models import Upload, UploadStatus
from app.uploads.schemas import CheckRequest, CheckResult, UploadCreate, UploadOut

logger = logging.getLogger(__name__)

CHUNK_BYTES = 8 * 1024**2
ARCHIVE = ".zip"


# --------------------------------------------------------------------------
# What may be uploaded.
# --------------------------------------------------------------------------


def _extension(name: str) -> str:
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def allowed_extension(name: str) -> bool:
    """On the allowlist (FR-060): every known kind, ``.zip``, and extras."""
    extra = {
        e.lower() if e.startswith(".") else f".{e.lower()}"
        for e in settings.UPLOAD_EXTRA_EXTENSIONS
    }
    return _extension(name) in known_extensions() | {ARCHIVE} | extra


def belongs_in_repository(name: str) -> bool:
    """Text a GitHub-backed catalog reads from git, never from an upload."""
    return classify(name) is FileKind.SCRIPT or _extension(name) == ".md"


def _segment(value: str) -> str:
    """One safe path segment, or an error."""
    seg = unicodedata.normalize("NFC", value.strip())
    if (
        not seg
        or seg in {".", ".."}
        or seg.startswith(".")
        or any(c in seg for c in "/\\\0")
        or any(unicodedata.category(c).startswith("C") for c in seg)
    ):
        raise InvalidUploadPathError(value)
    return seg


def clean_filename(name: str) -> str:
    """A bare file name, no folders."""
    return _segment(name)


def clean_dir(target: str) -> str:
    """A relative folder inside the project; "" for its root."""
    parts = [p for p in target.replace("\\", "/").split("/") if p.strip()]
    return "/".join(_segment(p) for p in parts)


# --------------------------------------------------------------------------
# The request side.
# --------------------------------------------------------------------------


def _out(upload: Upload) -> UploadOut:
    return UploadOut(
        id=upload.id,
        project_id=upload.project_id,
        filename=upload.filename,
        target_dir=upload.target_dir,
        size_bytes=upload.size_bytes,
        sha256=upload.sha256,
        received_bytes=upload.received_bytes,
        status=upload.status,
        error_code=upload.error_code,
        error=upload.error,
        result=upload.result,
        chunk_bytes=min(CHUNK_BYTES, settings.MAX_UPLOAD_CHUNK_BYTES),
    )


def _project_for(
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


def create_upload(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, body: UploadCreate
) -> UploadOut:
    """Open an upload, or resume the caller's open one for the same file."""
    project, catalog = _project_for(db, caller, project_id)
    sha = body.sha256.lower() if body.sha256 else None
    filename = clean_filename(body.filename)
    target_dir = clean_dir(body.target_dir)
    if not allowed_extension(filename):
        raise ExtensionNotAllowedError(filename)
    if (
        catalog.source_type is SourceType.GITHUB
        and not project.server_only
        and belongs_in_repository(filename)
    ):
        raise CatalogIsReadOnlyError(filename)
    limit = (
        settings.MAX_ARCHIVE_BYTES
        if _extension(filename) == ARCHIVE
        else settings.MAX_UPLOAD_FILE_BYTES
    )
    if body.size_bytes > limit:
        raise FileTooLargeError(limit)

    existing = db.scalar(
        select(Upload).where(
            Upload.project_id == project.id,
            Upload.created_by_user_id == caller.user.id,
            Upload.status == UploadStatus.RECEIVING,
            Upload.filename == filename,
            Upload.target_dir == target_dir,
            Upload.size_bytes == body.size_bytes,
            Upload.sha256.is_not_distinct_from(sha),
        )
    )
    if existing is not None:
        return _out(existing)
    upload = Upload(
        catalog_id=catalog.id,
        project_id=project.id,
        created_by_user_id=caller.user.id,
        filename=filename,
        target_dir=target_dir,
        size_bytes=body.size_bytes,
        sha256=sha,
        received_bytes=0,
        status=UploadStatus.RECEIVING,
        result={},
    )
    db.add(upload)
    db.flush()
    storage.staging_path(str(upload.id)).touch()
    if body.size_bytes == 0:
        _complete(db, upload)
    db.commit()
    return _out(upload)


def open_for_push(
    db: Session, caller: CallerInfo, catalog: Catalog, sha: str, size: int
) -> UploadOut:
    """Open an upload that belongs to no project yet (FR-333)."""
    existing = db.scalar(
        select(Upload).where(
            Upload.catalog_id == catalog.id,
            Upload.project_id.is_(None),
            Upload.created_by_user_id == caller.user.id,
            Upload.status == UploadStatus.RECEIVING,
            Upload.sha256 == sha,
            Upload.size_bytes == size,
        )
    )
    if existing is not None:
        return _out(existing)
    upload = Upload(
        catalog_id=catalog.id,
        project_id=None,
        created_by_user_id=caller.user.id,
        filename=sha,
        target_dir="",
        size_bytes=size,
        sha256=sha,
        received_bytes=0,
        status=UploadStatus.RECEIVING,
        result={},
    )
    db.add(upload)
    db.flush()
    storage.staging_path(str(upload.id)).touch()
    if size == 0:
        _complete(db, upload)
    db.commit()
    return _out(upload)


def _store_for_push(upload: Upload) -> None:
    """Check the bytes and store them by content, at once: nothing to derive."""
    staging = storage.staging_path(str(upload.id))
    sha = storage.sha256_file(staging)
    if sha == upload.sha256:
        storage.save_file(staging, storage.blob_key(upload.catalog_id, sha))
        upload.status = UploadStatus.DONE
    else:
        upload.status = UploadStatus.FAILED
        upload.error_code = "UPLOAD_CORRUPTED"
        upload.error = "The bytes that arrived are not those announced."
    staging.unlink(missing_ok=True)


def check_files(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, body: CheckRequest
) -> list[CheckResult]:
    """What sending each file would do, before any byte is sent."""
    project, _catalog = _project_for(db, caller, project_id)
    origin = copies.origin_of(db, project)
    if is_editable(db, origin) and origin.head:
        # It will go on top of the latest change, whichever is looked at.
        project = copies.open_change(db, origin, origin.head)
    current = {
        f.rel_path: f
        for f in db.scalars(
            select(ProjectFile).where(
                ProjectFile.project_id == project.id,
                ProjectFile.active,
                ProjectFile.origin != FileOrigin.GENERATED,
            )
        )
    }
    out: list[CheckResult] = []
    for item in body.files:
        target = clean_dir(item.target_dir)
        name = clean_filename(item.filename)
        rel = f"{target}/{name}" if target else name
        existing = current.get(rel)
        if existing is None:
            out.append(
                CheckResult(
                    filename=item.filename,
                    target_dir=target,
                    rel_path=rel,
                    status="new",
                )
            )
            continue
        out.append(
            CheckResult(
                filename=item.filename,
                target_dir=target,
                rel_path=rel,
                status="identical"
                if existing.content_hash == item.sha256.lower()
                else "replaces",
                existing_origin=existing.origin,
                existing_size_bytes=existing.size_bytes,
                existing_updated_at=existing.updated_at,
            )
        )
    return out


def _own_upload(
    db: Session, caller: CallerInfo, upload_id: uuid.UUID, *, lock: bool = False
) -> Upload:
    query = select(Upload).where(
        Upload.id == upload_id, Upload.created_by_user_id == caller.user.id
    )
    if lock:
        query = query.with_for_update()
    upload = db.scalar(query)
    if upload is None:
        raise UploadNotFoundError(upload_id)
    try:
        require_member(db, upload.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise UploadNotFoundError(upload_id) from exc
    return upload


def get_upload(db: Session, caller: CallerInfo, upload_id: uuid.UUID) -> UploadOut:
    """One of the caller's uploads."""
    return _out(_own_upload(db, caller, upload_id))


def _complete(db: Session, upload: Upload) -> None:
    if upload.project_id is None:
        _store_for_push(upload)
        return
    upload.status = UploadStatus.PROCESSING
    jobs.enqueue(db, jobs.INGEST_UPLOAD, {"upload_id": str(upload.id)})


def append_chunk(
    db: Session, caller: CallerInfo, upload_id: uuid.UUID, offset: int, data: bytes
) -> UploadOut:
    """Write ``data`` at ``offset``, which must be where the upload stands."""
    upload = _own_upload(db, caller, upload_id, lock=True)
    if upload.status is not UploadStatus.RECEIVING:
        raise UploadNotReceivingError(upload.status.value)
    if offset != upload.received_bytes:
        raise UploadOffsetMismatchError(upload.received_bytes)
    if upload.received_bytes + len(data) > upload.size_bytes:
        raise FileTooLargeError(upload.size_bytes)
    path = storage.staging_path(str(upload.id))
    with path.open("r+b" if path.exists() else "wb") as handle:
        # A write that died half-way left bytes past the recorded offset.
        handle.truncate(upload.received_bytes)
        handle.seek(upload.received_bytes)
        handle.write(data)
    upload.received_bytes += len(data)
    if upload.received_bytes == upload.size_bytes:
        _complete(db, upload)
    db.commit()
    return _out(upload)


def cancel_upload(db: Session, caller: CallerInfo, upload_id: uuid.UUID) -> None:
    """Stop an unfinished upload and drop its bytes."""
    upload = _own_upload(db, caller, upload_id, lock=True)
    if upload.status is UploadStatus.RECEIVING:
        upload.status = UploadStatus.CANCELLED
        storage.staging_path(str(upload.id)).unlink(missing_ok=True)
    db.commit()


def expire_abandoned(db: Session) -> int:
    """Cancel uploads nobody has sent a byte to for a day. Commits."""
    cutoff = utcnow().timestamp() - settings.UPLOAD_ABANDONED_AFTER_SECONDS
    stale = [
        u
        for u in db.scalars(
            select(Upload).where(Upload.status == UploadStatus.RECEIVING)
        )
        if u.updated_at.timestamp() < cutoff
    ]
    for upload in stale:
        upload.status = UploadStatus.CANCELLED
        storage.staging_path(str(upload.id)).unlink(missing_ok=True)
    db.commit()
    return len(stale)


# --------------------------------------------------------------------------
# The worker side.
# --------------------------------------------------------------------------


def is_output(project: Project, rel_path: str, output_dirs: list[str]) -> bool:
    """Whether a file sits in one of the catalog's output folders (FR-082)."""
    folders = rel_path.split("/")[:-1]
    return any(
        matches_pattern(name, "/".join([project.path, *folders[: i + 1]]), output_dirs)
        for i, name in enumerate(folders)
    )


def _attach(
    db: Session,
    upload: Upload,
    project: Project,
    catalog: Catalog,
    files: list[tuple[str, Path]],
) -> dict[str, list[str]]:
    """Store each file and point the project at it. No commit."""
    result: dict[str, list[str]] = {"files": [], "replaced": [], "unchanged": []}
    current = {
        f.rel_path: f
        for f in db.scalars(
            select(ProjectFile).where(
                ProjectFile.project_id == project.id,
                ProjectFile.active,
                ProjectFile.origin != FileOrigin.GENERATED,
            )
        )
    }
    for rel_path, path in files:
        sha = storage.sha256_file(path)
        key = storage.blob_key(catalog.id, sha)
        storage.save_file(path, key)
        size = path.stat().st_size
        kind = classify(rel_path)
        output = is_output(project, rel_path, catalog.output_dirs)
        existing = current.get(rel_path)
        if existing is not None and existing.content_hash == sha:
            result["unchanged"].append(rel_path)  # the same bytes: leave it be
            continue
        if existing is not None and existing.origin is FileOrigin.UPLOAD:
            existing.kind, existing.is_output = kind, output
            existing.size_bytes, existing.content_hash, existing.storage_key = (
                size,
                sha,
                key,
            )
            existing.uploaded_by_user_id = upload.created_by_user_id
            result["replaced"].append(rel_path)
        else:
            if existing is not None:  # the repository's copy steps aside
                existing.active = False
                db.flush()
                result["replaced"].append(rel_path)
            db.add(
                ProjectFile(
                    project_id=project.id,
                    rel_path=rel_path,
                    kind=kind,
                    is_output=output,
                    size_bytes=size,
                    content_hash=sha,
                    storage_key=key,
                    origin=FileOrigin.UPLOAD,
                    uploaded_by_user_id=upload.created_by_user_id,
                )
            )
        result["files"].append(rel_path)
    db.flush()
    return result


def output_path(project: Project, catalog: Catalog, name: str) -> str:
    """Where a print result goes in a project: its output folder."""
    for folder in [*catalog.output_dirs, "out"]:
        rel = f"{folder}/{clean_filename(name)}"
        if re.fullmatch(r"[\w-]+", folder) and is_output(
            project, rel, catalog.output_dirs
        ):
            return rel
    return clean_filename(name)


def attach_stored(  # noqa: PLR0913 — the file, whole
    db: Session,
    caller: CallerInfo,
    project: Project,
    *,
    rel_path: str,
    key: str,
    sha: str,
    size: int,
    spools: dict[int, str],
) -> Project:
    """Point a project at bytes already in its catalog's store. Commits.

    As an upload would: a file at the same path is replaced. ``spools``
    are the inventory filaments its slots were sliced for, by slot. The
    working copy of the change it makes.
    """
    catalog = db.get(Catalog, project.catalog_id)
    if catalog is None:
        raise ProjectNotFoundError
    project = copies.begin(db, copies.origin_of(db, project))
    existing = db.scalar(
        select(ProjectFile).where(
            ProjectFile.project_id == project.id,
            ProjectFile.rel_path == rel_path,
            ProjectFile.active,
            ProjectFile.origin != FileOrigin.GENERATED,
        )
    )
    if existing is not None:
        existing.active = False
        db.flush()
    file = ProjectFile(
        project_id=project.id,
        rel_path=rel_path,
        kind=classify(rel_path),
        is_output=is_output(project, rel_path, catalog.output_dirs),
        size_bytes=size,
        content_hash=sha,
        storage_key=key,
        origin=FileOrigin.UPLOAD,
        uploaded_by_user_id=caller.user.id,
    )
    db.add(file)
    db.flush()
    if rel_path.lower().endswith(".3mf"):
        # Read now, so that the project's price is there at once.
        summary = slices.summarize(db, file)
        # Kept with the file: the slice it came from may be deleted.
        summary.filaments = [
            {**f, "filament_id": spools.get(f.get("slot", 0))}
            for f in summary.filaments
        ]
    refresh_from_files(db, project)
    project.content_updated_at = utcnow()
    refresh_counters(db, catalog)
    made = copies.finish(
        db,
        project,
        ChangeEvent.SLICE,
        user_id=caller.user.id,
        channel=caller.channel,
    )
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="FILES_UPLOADED",
        target_type="project",
        target_id=made.origin_id,
        details={"path": made.path, "count": 1, "names": [rel_path]},
    )
    db.commit()
    return made


def _gather(
    upload: Upload, project: Project, catalog: Catalog, staging: Path, work: Path
) -> tuple[list[tuple[str, Path]], list[str]]:
    """The files an upload holds, as (project-relative path, local file)."""
    prefix = f"{upload.target_dir}/" if upload.target_dir else ""
    if _extension(upload.filename) != ARCHIVE:
        return [(prefix + upload.filename, staging)], []
    github = catalog.source_type is SourceType.GITHUB and not project.server_only

    def allowed(name: str) -> bool:
        return (
            allowed_extension(name)
            and _extension(name) != ARCHIVE
            and not (github and belongs_in_repository(name))
        )

    unpacked = unpack(staging, work, allowed)
    return [(prefix + rel, work / rel) for rel in unpacked.files], unpacked.skipped


def ingest(db: Session, upload_id: uuid.UUID) -> None:
    """Attach a finished upload's files to its project. Never raises."""
    upload = db.get(Upload, upload_id)
    if upload is None or upload.status is not UploadStatus.PROCESSING:
        return
    staging = storage.staging_path(str(upload.id))
    work = Path(tempfile.mkdtemp(prefix="piezario-upload-", dir=settings.WORK_DIR))
    try:
        project = db.get(Project, upload.project_id) if upload.project_id else None
        catalog = db.get(Catalog, upload.catalog_id)
        if (
            project is None
            or not project.active
            or catalog is None
            or not catalog.active
        ):
            raise ProjectNotFoundError
        if upload.sha256 and storage.sha256_file(staging) != upload.sha256:
            raise UploadCorruptedError
        project = copies.begin(db, copies.origin_of(db, project))
        files, skipped = _gather(upload, project, catalog, staging, work)
        result: dict[str, Any] = {
            **_attach(db, upload, project, catalog, files),
            "skipped": skipped,
        }
        if is_editable(db, project) and README in result["files"]:
            rederive(db, project)  # the uploaded README is now the project's text
        refresh_from_files(db, project)
        project.content_updated_at = utcnow()
        refresh_counters(db, catalog)
        made = copies.finish(
            db,
            project,
            ChangeEvent.UPLOAD,
            user_id=upload.created_by_user_id,
            channel=ActionChannel.WEB,
        )
        # Which change it is in, to go and look at it.
        result["change"] = made.shown_change
        audit_log.record(
            db,
            actor_user_id=upload.created_by_user_id,
            channel=ActionChannel.WEB,
            catalog_id=catalog.id,
            action="FILES_UPLOADED",
            target_type="project",
            target_id=made.origin_id,
            details={
                "path": made.path,
                "count": len(files),
                "names": [f for f, _ in files][:10],
            },
        )
        upload.status = UploadStatus.DONE
        upload.result = result
        db.commit()
    except AppExceptionError as exc:
        db.rollback()
        _fail(db, upload_id, exc.error_code, exc.message)
    except Exception:
        logger.exception("upload %s failed", upload_id)
        db.rollback()
        _fail(
            db,
            upload_id,
            "UPLOAD_FAILED",
            "Storing the upload failed on an unexpected error.",
        )
    finally:
        staging.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)


def _fail(db: Session, upload_id: uuid.UUID, code: str, message: str) -> None:
    upload = db.get(Upload, upload_id)
    if upload is not None:
        upload.status = UploadStatus.FAILED
        upload.error_code = code
        upload.error = message
        db.commit()


# --------------------------------------------------------------------------
# Removing an uploaded file.
# --------------------------------------------------------------------------


class FileNotDeletableError(AppExceptionError):
    """A file the repository provides; it goes away when git drops it."""

    def __init__(self) -> None:
        super().__init__(
            "FILE_NOT_DELETABLE",
            "This file comes from the repository. Remove it there and sync.",
            status_code=409,
        )


def delete_file(db: Session, caller: CallerInfo, file_id: uuid.UUID) -> int | None:
    """Remove an uploaded file from its project. Member.

    The change that leaves it out; None where a repository owns the project,
    which loses it at once.
    """
    row = db.execute(
        select(ProjectFile, Project)
        .join(Project, Project.id == ProjectFile.project_id)
        .where(ProjectFile.id == file_id, ProjectFile.active, Project.active)
    ).first()
    if row is None:
        raise ProjectFileNotFoundError(file_id)
    f, project = row
    try:
        catalog, _role = require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectFileNotFoundError(file_id) from exc
    if f.origin is not FileOrigin.UPLOAD:
        raise FileNotDeletableError
    rel_path = f.rel_path
    project = copies.begin(db, copies.origin_of(db, project))
    if project.id != f.project_id:
        f = db.scalar(
            select(ProjectFile).where(
                ProjectFile.project_id == project.id,
                ProjectFile.rel_path == rel_path,
                ProjectFile.active,
            )
        )
        if f is None:  # a later change left it out already
            raise ProjectFileNotFoundError(file_id)
    f.active = False
    project.content_updated_at = utcnow()
    if project.cover_file_id == f.id:
        project.cover_file_id = None
    db.flush()
    if f.rel_path == README and is_editable(db, project):
        rederive(db, project)
    refresh_from_files(db, project)
    refresh_counters(db, catalog)
    made = copies.finish(
        db,
        project,
        ChangeEvent.DELETE,
        user_id=caller.user.id,
        channel=caller.channel,
    )
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="FILE_DELETED",
        target_type="project",
        target_id=made.origin_id,
        details={"path": made.path, "file": rel_path},
    )
    db.commit()
    return made.shown_change
