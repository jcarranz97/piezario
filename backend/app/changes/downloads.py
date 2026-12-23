"""Signed links to old files, as ``app.downloads`` makes for current ones."""

import uuid

from sqlalchemy.orm import Session

from app.catalogs.models import Catalog
from app.changes import history, service
from app.changes.exceptions import ChangeNotFoundError, ChangePurgedError
from app.changes.models import ProjectChange, ProjectChangeFile
from app.config import settings
from app.dependencies import CallerInfo
from app.downloads import signing
from app.downloads.exceptions import ArchiveTooLargeError, DownloadLinkInvalidError
from app.downloads.schemas import DownloadLink
from app.downloads.service import Archive, archive_name, link_expiry, public_url
from app.projects.models import Project


def _live(db: Session, change_id: str) -> tuple[ProjectChange, Project]:
    """The change a link names, unless its project is gone."""
    v = db.get(ProjectChange, uuid.UUID(change_id))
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
    """A signed link to one file of a change. Member."""
    f = service.get_file(db, caller, project_id, number, path)
    token, expires = signing.sign("changefile", str(f.change_id), f.rel_path)
    return DownloadLink(
        url=public_url(f"/changes/signed/{token}"),
        expires_at=link_expiry(expires),
        filename=f.rel_path.rsplit("/", 1)[-1],
        size_bytes=f.size_bytes,
    )


def signed_file(db: Session, token: str) -> ProjectChangeFile:
    """The file a link opens."""
    link = signing.verify(token, "changefile")
    v, _project = _live(db, link.id)
    f = db.get(ProjectChangeFile, (v.id, link.version))
    if f is None or f.purged:
        raise DownloadLinkInvalidError
    return f


def _archive(db: Session, project: Project, v: ProjectChange) -> Archive:
    files = history.change_files(db, v.id)
    if purged := [f.rel_path for f in files if f.purged]:
        raise ChangePurgedError(purged)
    total = sum(f.size_bytes for f in files)
    if (
        total > settings.MAX_ARCHIVE_DOWNLOAD_BYTES
        or len(files) > settings.MAX_ARCHIVE_DOWNLOAD_FILES
    ):
        raise ArchiveTooLargeError(
            settings.MAX_ARCHIVE_DOWNLOAD_BYTES, settings.MAX_ARCHIVE_DOWNLOAD_FILES
        )
    folder = f"{archive_name(project).removesuffix('.zip')}-{v.number}"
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
    """A signed link to a change as one zip. Member (FR-328)."""
    project, _catalog = service.owned_project(db, caller, project_id)
    v = history.find(db, project.id, number)
    if v is None:
        raise ChangeNotFoundError
    archive = _archive(db, project, v)  # refuse now, not after the click
    token, expires = signing.sign("change", str(v.id), str(v.number))
    return DownloadLink(
        url=public_url(f"/changes/archive/{token}"),
        expires_at=link_expiry(expires),
        filename=archive.filename,
        size_bytes=archive.size_bytes,
    )


def signed_archive(db: Session, token: str) -> Archive:
    """The archive a link opens."""
    v, project = _live(db, signing.verify(token, "change").id)
    return _archive(db, project, v)
