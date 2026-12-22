"""Printers: the catalog's, and finding new ones."""

import uuid

from fastapi import APIRouter, Response

from app.dependencies import Caller, DbSession
from app.printers import service
from app.printers.schemas import PrinterIn, PrinterOut, PrinterPatch, ScanOut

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
    db: DbSession, caller: Caller, catalog_id: uuid.UUID, body: PrinterIn
) -> PrinterOut:
    """Add a printer by its address. Owner."""
    return service.add_printer(db, caller, catalog_id, body)


@router.patch("/printers/{printer_id}", response_model=PrinterOut)
def change_printer(
    db: DbSession, caller: Caller, printer_id: uuid.UUID, body: PrinterPatch
) -> PrinterOut:
    """Rename a printer, move it, or change its key. Owner."""
    return service.change_printer(db, caller, printer_id, body)


@router.delete("/printers/{printer_id}", status_code=204)
def remove_printer(db: DbSession, caller: Caller, printer_id: uuid.UUID) -> Response:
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
