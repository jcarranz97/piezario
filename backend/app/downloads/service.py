"""Issuing and honouring download links.

Membership is checked when a link is issued (FR-167); the link then
carries that decision for a few minutes, so whatever follows it — a
browser, the bot — needs no session. Serving re-checks that the file or
project still exists and has not changed.
"""

import datetime as dt
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalogs.exceptions import CatalogNotFoundError
from app.catalogs.models import Catalog
from app.config import settings
from app.dependencies import CallerInfo
from app.downloads import signing
from app.downloads.exceptions import ArchiveTooLargeError, DownloadLinkInvalidError
from app.downloads.schemas import DownloadLink
from app.permissions import require_member
from app.projects.exceptions import ProjectNotFoundError
from app.projects.models import FileOrigin, Project, ProjectFile
from app.projects.service import get_file


def public_url(path: str) -> str:
    """The API's own address for a path, when it knows it."""
    base = settings.PUBLIC_API_URL.rstrip("/")
    return f"{base}{path}" if base else path


def link_expiry(expires: int) -> dt.datetime:
    """When a link stops working."""
    return dt.datetime.fromtimestamp(expires, tz=dt.UTC)


def file_link(db: Session, caller: CallerInfo, file_id: uuid.UUID) -> DownloadLink:
    """A signed link to one file. Member."""
    f = get_file(db, caller, file_id)
    token, expires = signing.sign("file", str(f.id), f.content_hash)
    return DownloadLink(
        url=public_url(f"/files/signed/{token}"),
        expires_at=link_expiry(expires),
        filename=f.name,
        size_bytes=f.size_bytes,
    )


def signed_file(db: Session, token: str) -> ProjectFile:
    """The file a link opens, if it is still the same file."""
    link = signing.verify(token, "file")
    row = db.execute(
        select(ProjectFile)
        .join(Project, Project.id == ProjectFile.project_id)
        .join(Catalog, Catalog.id == Project.catalog_id)
        .where(
            ProjectFile.id == uuid.UUID(link.id),
            ProjectFile.active,
            Project.active,
            Catalog.active,
        )
    ).scalar_one_or_none()
    if row is None or row.content_hash != link.version:
        raise DownloadLinkInvalidError
    return row


@dataclass
class Archive:
    """What goes in a project's zip."""

    filename: str
    entries: list[tuple[str, str, int]]
    size_bytes: int


def archive_name(project: Project) -> str:
    """What a project's zip is called."""
    stem = re.sub(r"[^\w.-]+", "-", project.path.replace("/", "-")).strip("-")
    return f"{stem or 'project'}.zip"


def _archive(db: Session, project: Project) -> Archive:
    files = db.scalars(
        select(ProjectFile)
        .where(
            ProjectFile.project_id == project.id,
            ProjectFile.active,
            ProjectFile.origin != FileOrigin.GENERATED,
        )
        .order_by(ProjectFile.rel_path)
    ).all()
    total = sum(f.size_bytes for f in files)
    if (
        total > settings.MAX_ARCHIVE_DOWNLOAD_BYTES
        or len(files) > settings.MAX_ARCHIVE_DOWNLOAD_FILES
    ):
        raise ArchiveTooLargeError(
            settings.MAX_ARCHIVE_DOWNLOAD_BYTES, settings.MAX_ARCHIVE_DOWNLOAD_FILES
        )
    # A server-only project downloads as the folder to commit (FR-294):
    # its whole path, so unpacking it in models/ puts it in place.
    folder = (
        project.path
        if project.server_only
        else archive_name(project).removesuffix(".zip")
    )
    return Archive(
        filename=archive_name(project),
        entries=[
            (f"{folder}/{f.rel_path}", f.storage_key, f.size_bytes) for f in files
        ],
        size_bytes=total,
    )


def _version(project: Project) -> str:
    return project.content_updated_at.isoformat()


def archive_link(
    db: Session, caller: CallerInfo, project_id: uuid.UUID
) -> DownloadLink:
    """A signed link to the project's files as one zip. Member (FR-171)."""
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise ProjectNotFoundError
    try:
        require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise ProjectNotFoundError from exc
    archive = _archive(db, project)  # refuse now, not after the click
    token, expires = signing.sign("archive", str(project.id), _version(project))
    return DownloadLink(
        url=public_url(f"/projects/archive/{token}"),
        expires_at=link_expiry(expires),
        filename=archive.filename,
        size_bytes=archive.size_bytes,
    )


def signed_archive(db: Session, token: str) -> Archive:
    """The archive a link opens, if the project has not changed since."""
    link = signing.verify(token, "archive")
    project = db.get(Project, uuid.UUID(link.id))
    catalog = db.get(Catalog, project.catalog_id) if project else None
    if (
        project is None
        or not project.active
        or catalog is None
        or not catalog.active
        or _version(project) != link.version
    ):
        raise DownloadLinkInvalidError
    return _archive(db, project)
