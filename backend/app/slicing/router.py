"""Slicing routes (FR-299 to FR-308, FR-318, FR-319).

Members slice and read slices; admins install, test, activate and
remove slicer versions.
"""

import uuid
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import StreamingResponse

from app import storage
from app.dependencies import AdminUser, Caller, DbSession
from app.downloads.schemas import DownloadLink
from app.slicing import service
from app.slicing.schemas import (
    InstallIn,
    LabSourceOut,
    NameIn,
    PresetChoiceIn,
    PresetChoiceOut,
    PresetDefaultsIn,
    PresetsOut,
    ProcessSettingsOut,
    ProjectDefaultsIn,
    ReleaseOut,
    SliceCommentIn,
    SliceIn,
    SliceOut,
    SlicerFamilyOut,
    SlicerVersionOut,
    SliceSaveIn,
    SourceFileOut,
    SpoolOut,
)

router = APIRouter(tags=["slicing"])
FileKind = Literal["project", "run"]


# --- members -------------------------------------------------------------------


@router.get("/slicers", response_model=list[SlicerFamilyOut])
def list_slicers(db: DbSession, _caller: Caller) -> list[SlicerFamilyOut]:
    """The slicers and which version of each is active."""
    return service.list_families(db, with_versions=False)


@router.get("/catalogs/{catalog_id}/slicing/presets", response_model=PresetsOut)
def list_presets(  # noqa: PLR0913, PLR0917
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    family: str = Query(max_length=30),
    machine: str | None = Query(default=None, max_length=400),
    project: uuid.UUID | None = None,
) -> PresetsOut:
    """Machines, and for one machine the processes and filaments that suit it."""
    return service.list_presets(db, caller, catalog_id, family, machine, project)


@router.get(
    "/catalogs/{catalog_id}/slicing/process-settings",
    response_model=ProcessSettingsOut,
)
def process_settings(  # noqa: PLR0913, PLR0917
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    family: str = Query(max_length=30),
    machine: str = Query(max_length=400),
    process: str = Query(max_length=400),
    kind: Literal["project", "run"] | None = None,
    file_id: uuid.UUID | None = None,
) -> ProcessSettingsOut:
    """A process's settings, and what a file and its project change in them."""
    file = (kind, file_id) if kind and file_id else None
    return service.process_settings(
        db, caller, catalog_id, (family, machine, process), file
    )


@router.get("/catalogs/{catalog_id}/slicing/spools", response_model=list[SpoolOut])
def list_spools(db: DbSession, caller: Caller, catalog_id: uuid.UUID) -> list[SpoolOut]:
    """The inventory's spools, to give the slots."""
    return service.list_spools(db, caller, catalog_id)


@router.get("/catalogs/{catalog_id}/slicing/choice", response_model=PresetChoiceOut)
def preset_choice(
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    family: str = Query(max_length=30),
) -> PresetChoiceOut:
    """Which of the slicer's own presets the catalog's Lab offers."""
    return service.preset_choice(db, caller, catalog_id, family)


@router.put("/catalogs/{catalog_id}/slicing/choice", response_model=PresetChoiceOut)
def save_preset_choice(
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    body: PresetChoiceIn,
    family: str = Query(max_length=30),
) -> PresetChoiceOut:
    """Choose which of the slicer's own presets the catalog's Lab offers."""
    return service.save_preset_choice(db, caller, catalog_id, family, body)


@router.put("/catalogs/{catalog_id}/slicing/default", status_code=204)
def save_preset_defaults(
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    body: PresetDefaultsIn,
    family: str = Query(max_length=30),
) -> Response:
    """Set the process or filament preset the catalog's Lab starts with."""
    service.save_preset_defaults(db, caller, catalog_id, family, body)
    return Response(status_code=204)


@router.put("/projects/{project_id}/slicing/default", status_code=204)
def save_project_defaults(
    db: DbSession,
    caller: Caller,
    project_id: uuid.UUID,
    body: ProjectDefaultsIn,
    family: str = Query(max_length=30),
) -> Response:
    """Set the process or filament presets a project's files start with."""
    service.save_project_defaults(db, caller, project_id, family, body)
    return Response(status_code=204)


@router.get("/catalogs/{catalog_id}/lab/files", response_model=list[SourceFileOut])
def lab_files(
    db: DbSession,
    caller: Caller,
    catalog_id: uuid.UUID,
    q: str | None = Query(default=None, max_length=200),
) -> list[SourceFileOut]:
    """The catalog's .3mf and .stl files, to open one in the Lab."""
    return service.catalog_files(db, caller, catalog_id, q)


@router.get("/catalogs/{catalog_id}/lab/slices", response_model=list[SliceOut])
def recent_slices(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> list[SliceOut]:
    """The catalog's latest slices."""
    return service.recent(db, caller, catalog_id)


@router.get("/lab/source", response_model=LabSourceOut)
def lab_source(
    db: DbSession, caller: Caller, kind: FileKind, file_id: uuid.UUID
) -> LabSourceOut:
    """A file opened in the Lab, with the presets it was saved with."""
    return service.lab_source(db, caller, kind, file_id)


@router.get("/lab/slices", response_model=list[SliceOut])
def slice_history(
    db: DbSession, caller: Caller, kind: FileKind, file_id: uuid.UUID
) -> list[SliceOut]:
    """The recent slices of one file."""
    return service.history(db, caller, kind, file_id)


@router.post("/slices", response_model=SliceOut, status_code=status.HTTP_202_ACCEPTED)
def start_slice(db: DbSession, caller: Caller, body: SliceIn) -> SliceOut:
    """Queue a slice; the same request twice returns the first."""
    return service.start(db, caller, body)


@router.get("/slices/{slice_id}", response_model=SliceOut)
def get_slice(db: DbSession, caller: Caller, slice_id: uuid.UUID) -> SliceOut:
    """One slice, to poll."""
    return service.get(db, caller, slice_id)


@router.post("/slices/{slice_id}/save", response_model=SliceOut)
def save_to_project(
    db: DbSession, caller: Caller, slice_id: uuid.UUID, body: SliceSaveIn
) -> SliceOut:
    """Keep a slice as one of its project's files."""
    return service.save_to_project(db, caller, slice_id, replace=body.replace)


@router.patch("/slices/{slice_id}", response_model=SliceOut)
def name_slice(
    db: DbSession, caller: Caller, slice_id: uuid.UUID, body: NameIn
) -> SliceOut:
    """Name a slice."""
    return service.name_slice(db, caller, slice_id, body.name)


@router.delete("/slices/{slice_id}", status_code=204)
def delete_slice(db: DbSession, caller: Caller, slice_id: uuid.UUID) -> Response:
    """Delete a slice for good, with its files, prints and comments."""
    service.delete_slice(db, caller, slice_id)
    return Response(status_code=204)


@router.post("/slices/{slice_id}/prints", response_model=SliceOut)
def note_print(db: DbSession, caller: Caller, slice_id: uuid.UUID) -> SliceOut:
    """Count one more print of a slice."""
    return service.note_print(db, caller, slice_id)


@router.delete("/slices/{slice_id}/prints/latest", response_model=SliceOut)
def undo_print(db: DbSession, caller: Caller, slice_id: uuid.UUID) -> SliceOut:
    """Take back the latest print counted."""
    return service.undo_print(db, caller, slice_id)


@router.post("/slices/{slice_id}/comments", response_model=SliceOut)
def comment(
    db: DbSession, caller: Caller, slice_id: uuid.UUID, body: SliceCommentIn
) -> SliceOut:
    """Comment on a slice."""
    return service.comment(db, caller, slice_id, body.body)


@router.delete("/slices/{slice_id}/comments/{comment_id}", response_model=SliceOut)
def uncomment(
    db: DbSession, caller: Caller, slice_id: uuid.UUID, comment_id: uuid.UUID
) -> SliceOut:
    """Delete one's own comment."""
    return service.uncomment(db, caller, slice_id, comment_id)


@router.post("/slice-files/{file_id}/link", response_model=DownloadLink)
def file_link(db: DbSession, caller: Caller, file_id: uuid.UUID) -> DownloadLink:
    """A short-lived signed link to a slice's output."""
    return service.file_link(db, caller, file_id)


@router.get("/slice-files/signed/{token}")
def signed_file(db: DbSession, token: str) -> StreamingResponse:
    """Follow a slice output's link. No session: the signature decides."""
    f = service.signed_file(db, token)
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


# --- admins --------------------------------------------------------------------


@router.get("/admin/slicers", response_model=list[SlicerFamilyOut])
def admin_slicers(db: DbSession, _admin: AdminUser) -> list[SlicerFamilyOut]:
    """Every slicer with every installed version."""
    return service.list_families(db, with_versions=True)


@router.get("/admin/slicers/{family}/releases", response_model=list[ReleaseOut])
def releases(db: DbSession, _admin: AdminUser, family: str) -> list[ReleaseOut]:
    """Upstream releases that can be installed."""
    return service.list_releases(db, family)


@router.post(
    "/admin/slicers",
    response_model=SlicerVersionOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def install(db: DbSession, admin: AdminUser, body: InstallIn) -> SlicerVersionOut:
    """Download, check, unpack and test a release."""
    return service.start_install(db, admin, body.family, body.tag)


@router.post("/admin/slicers/{version_id}/activate", response_model=SlicerVersionOut)
def activate(
    db: DbSession, admin: AdminUser, version_id: uuid.UUID
) -> SlicerVersionOut:
    """Make this version the one slices use."""
    return service.activate(db, admin, version_id)


@router.post("/admin/slicers/{version_id}/test", response_model=SlicerVersionOut)
def retest(db: DbSession, admin: AdminUser, version_id: uuid.UUID) -> SlicerVersionOut:
    """Run the reference slice again."""
    return service.retest(db, admin, version_id)


@router.delete("/admin/slicers/{version_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove(db: DbSession, admin: AdminUser, version_id: uuid.UUID) -> Response:
    """Delete a version that is not active."""
    service.remove(db, admin, version_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/admin/slices/{slice_id}", response_model=SliceOut)
def admin_slice(db: DbSession, _admin: AdminUser, slice_id: uuid.UUID) -> SliceOut:
    """Any slice, a version's test slice included."""
    return service.admin_get(db, slice_id)
