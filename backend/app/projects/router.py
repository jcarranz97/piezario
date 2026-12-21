"""Projects and their files. Every route goes through the membership gate."""

import mimetypes
import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from app import storage
from app.dependencies import Caller, DbSession
from app.imports.kinds import FileKind
from app.projects import service
from app.projects.schemas import ProjectDetail, ProjectLookup, ProjectPage

router = APIRouter(tags=["projects"])

# FR-086: images and text inline, everything else as an attachment.
INLINE_KINDS = {FileKind.IMAGE, FileKind.DOC}
TEXT_TYPES = {".md": "text/plain", ".csv": "text/plain", ".txt": "text/plain"}
# A served file is never a page: an SVG or HTML file committed to a
# repository must not run script in the app's origin.
SANDBOX = "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"


@router.get("/catalogs/{catalog_id}/projects", response_model=ProjectPage)
def list_projects(  # noqa: PLR0913, PLR0917 — FastAPI query parameters
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    category: Annotated[str | None, Query(max_length=500)] = None,
    tag: Annotated[str | None, Query(max_length=120)] = None,
    capability: Annotated[list[str] | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 48,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProjectPage:
    """The project grid. Member."""
    return service.list_projects(
        db,
        caller,
        catalog_id,
        category=category,
        tag=tag,
        capabilities=capability or [],
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/catalogs/{catalog_id}/projects/by-path", response_model=ProjectLookup)
def project_by_path(
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    path: Annotated[str, Query(min_length=1, max_length=500)],
) -> ProjectLookup:
    """A project by its path, or where it moved to. Member."""
    return service.lookup_by_path(db, caller, catalog_id, path)


@router.get("/projects/{project_id}", response_model=ProjectDetail)
def get_project(db: DbSession, caller: Caller, project_id: uuid.UUID) -> ProjectDetail:
    """Full project detail. Member."""
    return service.get_project(db, caller, project_id)


@router.get("/files/{file_id}/content")
def file_content(
    db: DbSession,
    caller: Caller,
    file_id: uuid.UUID,
    download: bool = False,
) -> StreamingResponse:
    """Stream a file. Member (FR-085, FR-086)."""
    f = service.get_file(db, caller, file_id)
    suffix = "." + f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
    media_type = (
        TEXT_TYPES.get(suffix)
        or mimetypes.guess_type(f.name)[0]
        or "application/octet-stream"
    )
    inline = f.kind in INLINE_KINDS and not download
    disposition = "inline" if inline else "attachment"
    return StreamingResponse(
        storage.iter_blob(f.storage_key),
        media_type=media_type,
        headers={
            "Content-Length": str(f.size_bytes),
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(f.name)}",
            "Content-Security-Policy": SANDBOX,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
            "ETag": f'"{f.content_hash}"',
        },
    )
