"""Download routes.

Issuing a link needs a session and membership; following one needs
nothing but the link, which is what lets a browser or the bot fetch the
bytes straight from here.
"""

import uuid
from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app import storage
from app.dependencies import Caller, DbSession
from app.downloads import service
from app.downloads.archive import stream_zip
from app.downloads.schemas import DownloadLink

router = APIRouter(tags=["downloads"])

SANDBOX = "default-src 'none'; sandbox"


def attachment(filename: str) -> dict[str, str]:
    """Headers that download a file and let it do nothing."""
    return {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "Content-Security-Policy": SANDBOX,
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "Referrer-Policy": "no-referrer",
    }


@router.post("/files/{file_id}/link", response_model=DownloadLink)
def file_link(db: DbSession, caller: Caller, file_id: uuid.UUID) -> DownloadLink:
    """A short-lived signed link to one file. Member (FR-168)."""
    return service.file_link(db, caller, file_id)


@router.get("/files/signed/{token}")
def signed_file(db: DbSession, token: str) -> StreamingResponse:
    """Follow a file link. No session: the signature is the authority."""
    f = service.signed_file(db, token)
    return StreamingResponse(
        storage.iter_blob(f.storage_key),
        media_type="application/octet-stream",
        headers={"Content-Length": str(f.size_bytes), **attachment(f.name)},
    )


@router.post("/projects/{project_id}/archive/link", response_model=DownloadLink)
def archive_link(db: DbSession, caller: Caller, project_id: uuid.UUID) -> DownloadLink:
    """A signed link to every file of a project as one zip. Member (FR-171)."""
    return service.archive_link(db, caller, project_id)


@router.get("/projects/archive/{token}")
def signed_archive(db: DbSession, token: str) -> StreamingResponse:
    """Follow an archive link; the zip is built while it streams."""
    archive = service.signed_archive(db, token)
    return StreamingResponse(
        stream_zip(archive.entries),
        media_type="application/zip",
        headers=attachment(archive.filename),
    )
