"""The customizer routes (FR-271 to FR-280). Members only."""

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Response, status
from fastapi.responses import StreamingResponse

from app import storage
from app.customizer import removal, runs
from app.customizer.schemas import (
    CustomizerOut,
    CustomizerPatch,
    RunIn,
    RunOut,
    RunPatch,
)
from app.dependencies import Caller, DbSession
from app.downloads.schemas import DownloadLink

router = APIRouter(tags=["customizer"])


@router.get("/projects/{project_id}/customizer", response_model=CustomizerOut)
def get_form(db: DbSession, caller: Caller, project_id: uuid.UUID) -> CustomizerOut:
    """The form, or why there is none. Member (FR-272)."""
    return runs.get_form(db, caller, project_id)


@router.patch("/projects/{project_id}/customizer", response_model=CustomizerOut)
def set_enabled(
    db: DbSession, caller: Caller, project_id: uuid.UUID, body: CustomizerPatch
) -> CustomizerOut:
    """Switch it on or off for this project. Member (FR-280)."""
    return runs.set_enabled(db, caller, project_id, body.enabled)


@router.put("/projects/{project_id}/customizer/defaults", response_model=CustomizerOut)
def save_defaults(
    db: DbSession, caller: Caller, project_id: uuid.UUID, body: RunIn
) -> CustomizerOut:
    """Save these values as where the form starts. Member."""
    return runs.save_defaults(db, caller, project_id, body)


@router.delete(
    "/projects/{project_id}/customizer/defaults", response_model=CustomizerOut
)
def clear_defaults(
    db: DbSession, caller: Caller, project_id: uuid.UUID
) -> CustomizerOut:
    """Back to the script's own defaults. Member."""
    return runs.save_defaults(db, caller, project_id, None)


@router.post(
    "/projects/{project_id}/customizer/runs",
    response_model=RunOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_run(
    db: DbSession,
    caller: Caller,
    project_id: uuid.UUID,
    body: RunIn,
    response: Response,
) -> RunOut:
    """Queue a run; 200 with the earlier one when it already answers. Member."""
    run, created = runs.start(db, caller, project_id, body)
    if not created:
        response.status_code = status.HTTP_200_OK
    return run


@router.get("/projects/{project_id}/customizer/runs", response_model=list[RunOut])
def list_runs(db: DbSession, caller: Caller, project_id: uuid.UUID) -> list[RunOut]:
    """Recent runs, newest first. Member (FR-280)."""
    return runs.list_runs(db, caller, project_id)


@router.get("/customizer-runs/{run_id}", response_model=RunOut)
def get_run(db: DbSession, caller: Caller, run_id: uuid.UUID) -> RunOut:
    """Poll one run. Member."""
    return runs.get_run(db, caller, run_id)


@router.patch("/customizer-runs/{run_id}", response_model=RunOut)
def name_run(
    db: DbSession, caller: Caller, run_id: uuid.UUID, body: RunPatch
) -> RunOut:
    """Name a run. Member."""
    return runs.name_run(db, caller, run_id, body.name)


@router.delete("/customizer-runs/{run_id}", status_code=204)
def delete_run(db: DbSession, caller: Caller, run_id: uuid.UUID) -> Response:
    """Delete a run for good, with its files and their slices. Member."""
    removal.delete_run(db, caller, run_id)
    return Response(status_code=204)


@router.post("/customizer-files/{file_id}/link", response_model=DownloadLink)
def file_link(db: DbSession, caller: Caller, file_id: uuid.UUID) -> DownloadLink:
    """A short-lived signed link to a generated file. Member."""
    return runs.file_link(db, caller, file_id)


@router.get("/customizer-files/signed/{token}")
def signed_file(db: DbSession, token: str) -> StreamingResponse:
    """Follow a generated file's link. No session: the signature decides."""
    f = runs.signed_file(db, token)
    return StreamingResponse(
        storage.iter_blob(f.storage_key),
        media_type="application/octet-stream",
        headers={
            "Content-Length": str(f.size_bytes),
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.name)}",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
        },
    )
