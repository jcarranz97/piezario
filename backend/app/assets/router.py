"""Fonts and icons routes (FR-103 to FR-112, FR-296 to FR-298). Members only."""

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Header, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app import storage
from app.assets import service
from app.assets.models import AssetTree
from app.assets.schemas import AssetAdded, FontList, IconImport, IconList, IconSearch
from app.config import settings
from app.dependencies import Caller, DbSession
from app.uploads.exceptions import FileTooLargeError

router = APIRouter(tags=["assets"])

# An SVG may carry script; served under this policy it cannot run, even
# opened directly as a page (FR-298).
ASSET_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"
)


@router.get("/catalogs/{catalog_id}/fonts", response_model=FontList)
def list_fonts(db: DbSession, caller: Caller, catalog_id: uuid.UUID) -> FontList:
    """Every font in the catalog. Member."""
    return service.list_fonts(db, caller, catalog_id)


@router.get("/catalogs/{catalog_id}/icons", response_model=IconList)
def list_icons(db: DbSession, caller: Caller, catalog_id: uuid.UUID) -> IconList:
    """Every icon and icon folder. Member."""
    return service.list_icons(db, caller, catalog_id)


@router.post(
    "/catalogs/{catalog_id}/assets/{tree}",
    response_model=AssetAdded,
    status_code=status.HTTP_201_CREATED,
)
async def add_asset(  # noqa: PLR0913, PLR0917 — FastAPI parameters
    request: Request,
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    tree: AssetTree,
    path: Annotated[str, Query(min_length=1, max_length=700)],
    content_length: Annotated[int, Header(ge=0)],
    replace: bool = False,
) -> AssetAdded:
    """Add one file on the server; the body is its bytes (FR-296). Member."""
    cap = max(settings.MAX_FONT_BYTES, settings.MAX_ICON_FILE_BYTES)
    if content_length > cap:
        raise FileTooLargeError(cap)
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > cap:
            raise FileTooLargeError(cap)
    return await run_in_threadpool(
        service.add_asset, db, caller, catalog_id, tree, path, bytes(data), replace
    )


@router.delete("/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(db: DbSession, caller: Caller, asset_id: uuid.UUID) -> Response:
    """Remove a file added on the server. Member."""
    service.delete_asset(db, caller, asset_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/assets/{asset_id}/content")
def asset_content(
    db: DbSession, caller: Caller, asset_id: uuid.UUID
) -> StreamingResponse:
    """The file itself, inline, for @font-face and <img> (FR-106, FR-112)."""
    a = service.open_asset(db, caller, asset_id)
    return StreamingResponse(
        storage.iter_blob(a.storage_key),
        media_type=service.media_type(a.name),
        headers={
            "Content-Length": str(a.size_bytes),
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(a.name)}",
            "Content-Security-Policy": ASSET_CSP,
            "X-Content-Type-Options": "nosniff",
            # The browser asks with ?v=<hash>, so a changed file is a new URL.
            "Cache-Control": "private, max-age=31536000, immutable",
            "ETag": f'"{a.content_hash}"',
        },
    )


@router.get("/icons/search", response_model=IconSearch)
def search_icons(
    caller: Caller,  # noqa: ARG001 — signed in, even though no catalog is read
    term: Annotated[str, Query(max_length=100)] = "",
    start: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> IconSearch:
    """Search the online public-domain library (FR-109)."""
    return service.search_icons(term, start)


@router.post(
    "/catalogs/{catalog_id}/icons/import",
    response_model=AssetAdded,
    status_code=status.HTTP_201_CREATED,
)
def import_icon(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: IconImport
) -> AssetAdded:
    """Save an online icon into a folder (FR-110). Member."""
    return service.import_icon(db, caller, catalog_id, body.url, body.folder)
