"""Projects and their files. Every route goes through the membership gate."""

import mimetypes
import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import StreamingResponse

from app import storage
from app.changes.models import ProjectChangeFile
from app.dependencies import Caller, DbSession
from app.imports.kinds import FileKind
from app.projects import editing, listings, service
from app.projects.models import ProjectFile
from app.projects.schemas import (
    ListingIn,
    ListingOut,
    ProjectArchive,
    ProjectCreate,
    ProjectDetail,
    ProjectLookup,
    ProjectMove,
    ProjectPage,
    Readme,
)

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
    place: Annotated[str | None, Query(max_length=60)] = None,
    archived: Annotated[bool, Query()] = False,
    unreleased: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 48,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProjectPage:
    """The project grid; ``archived`` adds those put away. Member."""
    return service.list_projects(
        db,
        caller,
        catalog_id,
        category=category,
        tag=tag,
        capabilities=capability or [],
        search=search,
        place=place,
        archived=archived,
        unreleased=unreleased,
        limit=limit,
        offset=offset,
    )


@router.get("/catalogs/{catalog_id}/projects/by-path", response_model=ProjectLookup)
def project_by_path(  # noqa: PLR0913, PLR0917 — FastAPI parameters
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    path: Annotated[str, Query(min_length=1, max_length=500)],
    change: Annotated[int | None, Query(ge=1)] = None,
    release: Annotated[int | None, Query(ge=1)] = None,
) -> ProjectLookup:
    """A project by its path, or where it moved to. Member.

    The latest release, or the change or release asked for (FR-341).
    """
    return service.lookup_by_path(db, caller, catalog_id, path, change, release)


@router.get("/projects/{project_id}", response_model=ProjectDetail)
def get_project(db: DbSession, caller: Caller, project_id: uuid.UUID) -> ProjectDetail:
    """Full project detail. Member."""
    return service.get_project(db, caller, project_id)


@router.post(
    "/projects/{project_id}/listings",
    response_model=ListingOut,
    status_code=status.HTTP_201_CREATED,
)
def add_listing(
    db: DbSession, caller: Caller, project_id: uuid.UUID, body: ListingIn
) -> ListingOut:
    """Add a link to where a project is sold. Member."""
    return listings.add(db, caller, project_id, body)


@router.delete("/listings/{listing_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_listing(db: DbSession, caller: Caller, listing_id: uuid.UUID) -> Response:
    """Take a selling link away. Member."""
    listings.remove(db, caller, listing_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/files/{file_id}/content")
def file_content(
    db: DbSession,
    caller: Caller,
    file_id: uuid.UUID,
    download: bool = False,
) -> StreamingResponse:
    """Stream a file. Member (FR-085, FR-086)."""
    f = service.get_file(db, caller, file_id)
    return serve(f, download=download)


def serve(
    f: ProjectFile | ProjectChangeFile, *, download: bool = False
) -> StreamingResponse:
    """A stored file as a response that can do nothing where it is opened."""
    name = f.rel_path.rsplit("/", 1)[-1]
    suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    media_type = (
        TEXT_TYPES.get(suffix)
        or mimetypes.guess_type(name)[0]
        or "application/octet-stream"
    )
    inline = f.kind in INLINE_KINDS and not download
    disposition = "inline" if inline else "attachment"
    return StreamingResponse(
        storage.iter_blob(f.storage_key),
        media_type=media_type,
        headers={
            "Content-Length": str(f.size_bytes),
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(name)}",
            "Content-Security-Policy": SANDBOX,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
            "ETag": f'"{f.content_hash}"',
        },
    )


@router.put("/projects/{project_id}/archived", response_model=ProjectDetail)
def archive_project(
    db: DbSession, caller: Caller, project_id: uuid.UUID, body: ProjectArchive
) -> ProjectDetail:
    """Put a project away, or bring it back. Member; any project (FR-325)."""
    editing.archive_project(db, caller, project_id, archived=body.archived)
    return service.get_project(db, caller, project_id)


# --- Projects the server owns (FR-293, FR-055) ------------------------------


@router.post(
    "/catalogs/{catalog_id}/projects",
    response_model=ProjectDetail,
    status_code=status.HTTP_201_CREATED,
)
def create_project(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: ProjectCreate
) -> ProjectDetail:
    """A new project; in a GitHub-backed catalog it is server-only. Member."""
    project = editing.create_project(db, caller, catalog_id, body)
    return service.get_project(db, caller, project.id)


@router.get("/projects/{project_id}/readme", response_model=Readme)
def get_readme(db: DbSession, caller: Caller, project_id: uuid.UUID) -> Readme:
    """The README in the editor's parts. Member; editable projects."""
    return editing.get_readme(db, caller, project_id)


@router.put("/projects/{project_id}/readme", response_model=ProjectDetail)
def save_readme(
    db: DbSession, caller: Caller, project_id: uuid.UUID, body: Readme
) -> ProjectDetail:
    """Write the README. Member; editable projects."""
    saved = editing.save_readme(db, caller, project_id, body)
    return service.get_project(db, caller, saved.id)


@router.patch("/projects/{project_id}", response_model=ProjectDetail)
def move_project(
    db: DbSession, caller: Caller, project_id: uuid.UUID, body: ProjectMove
) -> ProjectDetail:
    """Rename or move; the old path redirects. Member; editable projects."""
    editing.move_project(db, caller, project_id, body)
    return service.get_project(db, caller, project_id)


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(db: DbSession, caller: Caller, project_id: uuid.UUID) -> Response:
    """Remove a project the server owns. Member."""
    editing.delete_project(db, caller, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
