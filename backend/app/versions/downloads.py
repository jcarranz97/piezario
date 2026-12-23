"""Signed links to old files, as ``app.downloads`` makes for current ones."""

import uuid

from sqlalchemy.orm import Session

from app.catalogs.models import Catalog
from app.config import settings
from app.dependencies import CallerInfo
from app.downloads import signing
from app.downloads.exceptions import ArchiveTooLargeError, DownloadLinkInvalidError
from app.downloads.schemas import DownloadLink
from app.downloads.service import Archive, archive_name, link_expiry, public_url
from app.projects.models import Project
from app.versions import history, service
from app.versions.exceptions import VersionNotFoundError, VersionPurgedError
from app.versions.models import ProjectVersion, ProjectVersionFile


def _live(db: Session, version_id: str) -> tuple[ProjectVersion, Project]:
    """The version a link names, unless its project is gone."""
    v = db.get(ProjectVersion, uuid.UUID(version_id))
    project = db.get(Project, v.project_id) if v else None
    catalog = db.get(Catalog, project.catalog_id) if project else None
    if (
        v is None
        or project is None
        or not project.active
        or catalog is None
        or not catalog.active
    ):
        raise DownloadLinkInvalidError
    return v, project


def file_link(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, number: int, path: str
) -> DownloadLink:
    """A signed link to one file of a version. Member."""
    f = service.get_file(db, caller, project_id, number, path)
    token, expires = signing.sign("versionfile", str(f.version_id), f.rel_path)
    return DownloadLink(
        url=public_url(f"/versions/signed/{token}"),
        expires_at=link_expiry(expires),
        filename=f.rel_path.rsplit("/", 1)[-1],
        size_bytes=f.size_bytes,
    )


def signed_file(db: Session, token: str) -> ProjectVersionFile:
    """The file a link opens."""
    link = signing.verify(token, "versionfile")
    v, _project = _live(db, link.id)
    f = db.get(ProjectVersionFile, (v.id, link.version))
    if f is None or f.purged:
        raise DownloadLinkInvalidError
    return f


def _archive(db: Session, project: Project, v: ProjectVersion) -> Archive:
    files = history.version_files(db, v.id)
    if purged := [f.rel_path for f in files if f.purged]:
        raise VersionPurgedError(purged)
    total = sum(f.size_bytes for f in files)
    if (
        total > settings.MAX_ARCHIVE_DOWNLOAD_BYTES
        or len(files) > settings.MAX_ARCHIVE_DOWNLOAD_FILES
    ):
        raise ArchiveTooLargeError(
            settings.MAX_ARCHIVE_DOWNLOAD_BYTES, settings.MAX_ARCHIVE_DOWNLOAD_FILES
        )
    folder = f"{archive_name(project).removesuffix('.zip')}-v{v.number}"
    return Archive(
        filename=f"{folder}.zip",
        entries=[
            (f"{folder}/{f.rel_path}", f.storage_key, f.size_bytes) for f in files
        ],
        size_bytes=total,
    )


def archive_link(
    db: Session, caller: CallerInfo, project_id: uuid.UUID, number: int
) -> DownloadLink:
    """A signed link to a version as one zip. Member (FR-328)."""
    project, _catalog = service.owned_project(db, caller, project_id)
    v = history.find(db, project.id, number)
    if v is None:
        raise VersionNotFoundError
    archive = _archive(db, project, v)  # refuse now, not after the click
    token, expires = signing.sign("version", str(v.id), str(v.number))
    return DownloadLink(
        url=public_url(f"/versions/archive/{token}"),
        expires_at=link_expiry(expires),
        filename=archive.filename,
        size_bytes=archive.size_bytes,
    )


def signed_archive(db: Session, token: str) -> Archive:
    """The archive a link opens."""
    v, project = _live(db, signing.verify(token, "version").id)
    return _archive(db, project, v)
