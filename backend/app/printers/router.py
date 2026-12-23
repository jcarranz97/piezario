"""Printers: the catalog's, and finding new ones."""

import uuid
from typing import Literal

from fastapi import APIRouter, Response

from app.dependencies import Caller, DbSession, SessionCaller
from app.printers import camera, queue, service
from app.printers.schemas import (
    CheckIn,
    CheckOut,
    MoveIn,
    PrinterIn,
    PrinterOut,
    PrinterPatch,
    PrintJobOut,
    ScanOut,
    SendIn,
)

router = APIRouter(tags=["printers"])


@router.get("/catalogs/{catalog_id}/printers", response_model=list[PrinterOut])
def list_printers(
    db: DbSession, caller: Caller, catalog_id: uuid.UUID
) -> list[PrinterOut]:
    """The catalog's printers and their live state."""
    return service.list_printers(db, caller, catalog_id)


@router.post(
    "/catalogs/{catalog_id}/printers", response_model=PrinterOut, status_code=201
)
def add_printer(
    db: DbSession, caller: SessionCaller, catalog_id: uuid.UUID, body: PrinterIn
) -> PrinterOut:
    """Add a printer by its address. Owner."""
    return service.add_printer(db, caller, catalog_id, body)


@router.patch("/printers/{printer_id}", response_model=PrinterOut)
def change_printer(
    db: DbSession, caller: SessionCaller, printer_id: uuid.UUID, body: PrinterPatch
) -> PrinterOut:
    """Rename a printer, move it, or change its key. Owner."""
    return service.change_printer(db, caller, printer_id, body)


@router.delete("/printers/{printer_id}", status_code=204)
def remove_printer(
    db: DbSession, caller: SessionCaller, printer_id: uuid.UUID
) -> Response:
    """Remove a printer from the catalog. Owner."""
    service.remove_printer(db, caller, printer_id)
    return Response(status_code=204)


@router.post(
    "/catalogs/{catalog_id}/printer-scans", response_model=ScanOut, status_code=202
)
def start_scan(db: DbSession, caller: Caller, catalog_id: uuid.UUID) -> ScanOut:
    """Look for printers on the local network. Owner."""
    return service.start_scan(db, caller, catalog_id)


@router.get("/printer-scans/{scan_id}", response_model=ScanOut)
def get_scan(db: DbSession, caller: Caller, scan_id: uuid.UUID) -> ScanOut:
    """A scan, to poll. Owner."""
    return service.get_scan(db, caller, scan_id)


@router.post("/printers/{printer_id}/check", response_model=CheckOut)
def check(
    db: DbSession, caller: Caller, printer_id: uuid.UUID, body: CheckIn
) -> CheckOut:
    """Whether a plate can go to a printer, and from which toolheads."""
    return queue.check(db, caller, printer_id, body)


@router.post("/printers/{printer_id}/jobs", response_model=PrintJobOut, status_code=201)
def send(
    db: DbSession, caller: SessionCaller, printer_id: uuid.UUID, body: SendIn
) -> PrintJobOut:
    """Put a plate in a printer's queue."""
    return queue.send(db, caller, printer_id, body)


@router.get("/printers/{printer_id}/history", response_model=list[PrintJobOut])
def history(db: DbSession, caller: Caller, printer_id: uuid.UUID) -> list[PrintJobOut]:
    """What a printer has printed for the catalog."""
    return queue.history(db, caller, printer_id)


@router.get("/printers/{printer_id}/camera", response_class=Response)
def look(db: DbSession, caller: Caller, printer_id: uuid.UUID) -> Response:
    """What the printer's camera sees; 204 while it wakes."""
    image = camera.look(db, caller, printer_id)
    if image is None:
        return Response(status_code=204)
    return Response(
        image,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/projects/{project_id}/prints", response_model=list[PrintJobOut])
def project_prints(
    db: DbSession, caller: Caller, project_id: uuid.UUID
) -> list[PrintJobOut]:
    """What was printed of a project, on any printer."""
    return queue.of_project(db, caller, project_id)


def _png(image: bytes) -> Response:
    # The print it is of never changes; who may see it can.
    return Response(
        image,
        media_type="image/png",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/printers/{printer_id}/picture", response_class=Response)
def printer_picture(db: DbSession, caller: Caller, printer_id: uuid.UUID) -> Response:
    """What a printer is printing, from the file's own picture."""
    return _png(service.picture(db, caller, printer_id))


@router.get("/print-jobs/{job_id}/picture", response_class=Response)
def print_picture(db: DbSession, caller: Caller, job_id: uuid.UUID) -> Response:
    """A print, as it was drawn when it was sent."""
    return _png(queue.picture(db, caller, job_id))


@router.post("/printers/{printer_id}/bed-clear", status_code=204)
def bed_clear(db: DbSession, caller: SessionCaller, printer_id: uuid.UUID) -> Response:
    """Say the bed is clear, so the next print may start."""
    queue.bed_clear(db, caller, printer_id)
    return Response(status_code=204)


@router.post("/print-jobs/{job_id}/move", response_model=PrintJobOut)
def move(
    db: DbSession, caller: SessionCaller, job_id: uuid.UUID, body: MoveIn
) -> PrintJobOut:
    """Reorder a waiting print."""
    return queue.move(db, caller, job_id, body.direction)


@router.post("/print-jobs/{job_id}/{what}", response_model=PrintJobOut)
def ask(
    db: DbSession,
    caller: SessionCaller,
    job_id: uuid.UUID,
    what: Literal["pause", "resume", "cancel"],
) -> PrintJobOut:
    """Pause, resume or cancel a print."""
    return queue.ask(db, caller, job_id, what)
