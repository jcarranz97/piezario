"""Upload routes. Members only, through the same gate as everything else."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from app.config import settings
from app.dependencies import Caller, DbSession
from app.uploads import service
from app.uploads.exceptions import FileTooLargeError
from app.uploads.schemas import CheckRequest, CheckResult, UploadCreate, UploadOut

router = APIRouter(tags=["uploads"])


@router.post(
    "/projects/{project_id}/uploads",
    response_model=UploadOut,
    status_code=status.HTTP_201_CREATED,
)
def create_upload(
    db: DbSession, caller: Caller, project_id: uuid.UUID, body: UploadCreate
) -> UploadOut:
    """Announce a file. Resumes the caller's open upload of the same file."""
    return service.create_upload(db, caller, project_id, body)


@router.post("/projects/{project_id}/uploads/check", response_model=list[CheckResult])
def check_files(
    db: DbSession, caller: Caller, project_id: uuid.UUID, body: CheckRequest
) -> list[CheckResult]:
    """Before sending: is each file new, already there, or a replacement?"""
    return service.check_files(db, caller, project_id, body)


@router.get("/uploads/{upload_id}", response_model=UploadOut)
def get_upload(db: DbSession, caller: Caller, upload_id: uuid.UUID) -> UploadOut:
    """Where one of the caller's uploads stands."""
    return service.get_upload(db, caller, upload_id)


@router.put("/uploads/{upload_id}/content", response_model=UploadOut)
async def put_chunk(  # noqa: PLR0913, PLR0917 — FastAPI parameters
    request: Request,
    db: DbSession,
    caller: Caller,
    upload_id: uuid.UUID,
    upload_offset: Annotated[int, Header(ge=0)],
    content_length: Annotated[int, Header(ge=0)],
) -> UploadOut:
    """Append raw bytes at ``Upload-Offset`` (FR-054)."""
    if content_length > settings.MAX_UPLOAD_CHUNK_BYTES:
        raise FileTooLargeError(settings.MAX_UPLOAD_CHUNK_BYTES)
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > settings.MAX_UPLOAD_CHUNK_BYTES:
            raise FileTooLargeError(settings.MAX_UPLOAD_CHUNK_BYTES)
    return await run_in_threadpool(
        service.append_chunk, db, caller, upload_id, upload_offset, bytes(data)
    )


@router.delete("/uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_upload(db: DbSession, caller: Caller, upload_id: uuid.UUID) -> Response:
    """Stop an unfinished upload."""
    service.cancel_upload(db, caller, upload_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(db: DbSession, caller: Caller, file_id: uuid.UUID) -> Response:
    """Remove an uploaded file from its project."""
    service.delete_file(db, caller, file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
