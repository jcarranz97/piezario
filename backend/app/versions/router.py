"""Versions, pushing and purging. Members, through the usual gate."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import StreamingResponse

from app import storage
from app.dependencies import Caller, DbSession
from app.downloads.archive import stream_zip
from app.downloads.router import attachment
from app.downloads.schemas import DownloadLink
from app.projects.router import serve
from app.uploads.schemas import UploadOut
from app.versions import downloads, purge as purging, push as pushing, service
from app.versions.schemas import (
    BlobIn,
    Comparison,
    HashesIn,
    HashesOut,
    PurgeIn,
    PurgeOut,
    PushIn,
    PushOut,
    RestoreIn,
    Tree,
    VersionDetail,
    VersionEdit,
    VersionPage,
)

router = APIRouter(tags=["versions"])
ONE = "/projects/{project_id}/versions/{number}"
FilePath = Annotated[str, Query(min_length=1, max_length=700)]


@router.get("/projects/{project_id}/versions", response_model=VersionPage)
def list_versions(
    db: DbSession,
    caller: Caller,
    project_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> VersionPage:
    """A project's history, the latest first. Member (FR-328)."""
    return service.list_versions(db, caller, project_id, limit, offset)


@router.get(ONE, response_model=VersionDetail)
def get_version(
    db: DbSession, caller: Caller, project_id: uuid.UUID, number: int
) -> VersionDetail:
    """One version and its files. Member."""
    return service.get_version(db, caller, project_id, number)


@router.patch(ONE, response_model=VersionDetail)
def edit_version(
    db: DbSession,
    caller: Caller,
    project_id: uuid.UUID,
    number: int,
    body: VersionEdit,
) -> VersionDetail:
    """Its description, and whether to keep it. Member (FR-330)."""
    return service.edit(db, caller, project_id, number, body)


@router.get(f"{ONE}/compare", response_model=Comparison)
def compare(
    db: DbSession, caller: Caller, project_id: uuid.UUID, number: int, to: int
) -> Comparison:
    """What changed from this version to another. Member (FR-328)."""
    return service.compare(db, caller, project_id, number, to)


@router.get(f"{ONE}/content")
def content(  # noqa: PLR0913, PLR0917 — FastAPI parameters
    db: DbSession,
    caller: Caller,
    project_id: uuid.UUID,
    number: int,
    path: FilePath,
    download: bool = False,
) -> StreamingResponse:
    """A file as this version had it. Member."""
    f = service.get_file(db, caller, project_id, number, path)
    return serve(f, download=download)


@router.post(f"{ONE}/link", response_model=DownloadLink)
def file_link(
    db: DbSession, caller: Caller, project_id: uuid.UUID, number: int, path: FilePath
) -> DownloadLink:
    """A signed link to a file of this version. Member."""
    return downloads.file_link(db, caller, project_id, number, path)


@router.post(f"{ONE}/archive/link", response_model=DownloadLink)
def archive_link(
    db: DbSession, caller: Caller, project_id: uuid.UUID, number: int
) -> DownloadLink:
    """A signed link to the whole version as a zip. Member."""
    return downloads.archive_link(db, caller, project_id, number)


@router.get("/versions/signed/{token}")
def signed_file(db: DbSession, token: str) -> StreamingResponse:
    """Follow a file link. No session: the signature is the authority."""
    f = downloads.signed_file(db, token)
    return StreamingResponse(
        storage.iter_blob(f.storage_key),
        media_type="application/octet-stream",
        headers={
            "Content-Length": str(f.size_bytes),
            **attachment(f.rel_path.rsplit("/", 1)[-1]),
        },
    )


@router.get("/versions/archive/{token}")
def signed_archive(db: DbSession, token: str) -> StreamingResponse:
    """Follow an archive link; the zip is built while it streams."""
    archive = downloads.signed_archive(db, token)
    return StreamingResponse(
        stream_zip(archive.entries),
        media_type="application/zip",
        headers=attachment(archive.filename),
    )


@router.post(f"{ONE}/restore", response_model=VersionDetail)
def restore(
    db: DbSession,
    caller: Caller,
    project_id: uuid.UUID,
    number: int,
    body: RestoreIn | None = None,
) -> VersionDetail:
    """Make a new version out of this one. Member (FR-329)."""
    return service.restore(db, caller, project_id, number, body or RestoreIn())


# --- pushing ----------------------------------------------------------------------


@router.get("/catalogs/{catalog_id}/tree", response_model=Tree)
def tree(db: DbSession, caller: Caller, catalog_id: uuid.UUID) -> Tree:
    """Every project the server owns, its version and files. Member (FR-335)."""
    return pushing.tree(db, caller, catalog_id)


@router.post("/catalogs/{catalog_id}/blobs/missing", response_model=HashesOut)
def missing(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: HashesIn
) -> HashesOut:
    """Which of these contents the catalog lacks. Member (FR-333)."""
    return pushing.missing(db, caller, catalog_id, body)


@router.post(
    "/catalogs/{catalog_id}/blobs",
    response_model=UploadOut,
    status_code=status.HTTP_201_CREATED,
)
def open_blob(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: BlobIn
) -> UploadOut:
    """Announce bytes for a push; send them as any upload's. Member."""
    return pushing.open_blob(db, caller, catalog_id, body)


@router.post("/catalogs/{catalog_id}/push", response_model=PushOut)
def push(
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    body: PushIn,
    response: Response,
) -> PushOut:
    """Make a project's next version. Member (FR-332)."""
    out = pushing.push(db, caller, catalog_id, body)
    if out.created:
        response.status_code = status.HTTP_201_CREATED
    return out


@router.post("/catalogs/{catalog_id}/purge", response_model=PurgeOut)
def purge(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: PurgeIn
) -> PurgeOut:
    """Report, or purge, old versions. Owner (FR-331)."""
    return purging.purge(db, caller, catalog_id, body)
