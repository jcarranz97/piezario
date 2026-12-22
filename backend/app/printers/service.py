"""Adding, listing and removing printers (FR-309 to FR-311).

Nothing here talks to a printer: that is the bridge's alone (NFR-025).
A printer is added by its address and the bridge fills in the rest.
"""

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit_log import service as audit
from app.catalogs.exceptions import CatalogNotFoundError
from app.dependencies import CallerInfo
from app.exceptions import AppExceptionError
from app.jobs.models import JobStatus
from app.models import utcnow
from app.permissions import require_member, require_owner
from app.printers import bambu, moonraker
from app.printers.models import (
    RUNNING,
    Printer,
    PrinterKind,
    PrinterScan,
    PrintJob,
    PrintStatus,
)
from app.printers.schemas import (
    FoundPrinter,
    PrinterIn,
    PrinterOut,
    PrinterPatch,
    PrinterState,
    ScanOut,
)
from app.sources import crypto

SILENT = dt.timedelta(seconds=30)


class PrinterNotFoundError(AppExceptionError):
    """No such printer or scan in the caller's catalogs."""

    def __init__(self) -> None:
        super().__init__("PRINTER_NOT_FOUND", "No such printer.", status_code=404)


class PrinterExistsError(AppExceptionError):
    """The catalog already has the printer at that address."""

    def __init__(self) -> None:
        super().__init__(
            "PRINTER_EXISTS",
            "The catalog already has a printer at that address.",
            status_code=409,
        )


class PrinterBusyError(AppExceptionError):
    """It is printing something this catalog sent it."""

    def __init__(self) -> None:
        super().__init__(
            "PRINTER_BUSY",
            "It is printing something sent from here; wait or cancel it first.",
            status_code=409,
        )


def _state(p: Printer) -> PrinterState:
    if p.status_at is None or p.status is None:
        return "offline" if p.contact_error else "connecting"
    if utcnow() - p.status_at > SILENT:
        return "offline"
    return p.status.get("state") or "idle"


def _out(p: Printer) -> PrinterOut:
    return PrinterOut(
        id=p.id,
        name=p.name,
        kind=p.kind.value,
        address=p.address,
        port=p.port,
        has_api_key=p.credentials is not None,
        model=p.model,
        serial=p.serial,
        firmware=p.firmware,
        nozzles=p.nozzles,
        state=_state(p),
        status=p.status,
        status_at=p.status_at,
        contact_error=p.contact_error,
        bed_clear=p.bed_clear,
        has_picture=p.has_picture and p.picture_of == (p.status or {}).get("job"),
    )


def list_printers(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID
) -> list[PrinterOut]:
    """The catalog's printers and how they are. Member."""
    require_member(db, catalog_id, caller.user)
    rows = db.scalars(
        select(Printer)
        .where(Printer.catalog_id == catalog_id, Printer.active)
        .order_by(Printer.name)
    )
    from app.printers import queue  # noqa: PLC0415 — it builds on this module

    return [
        _out(p).model_copy(update={"jobs": queue.of_printer(db, p.id)}) for p in rows
    ]


def _owned(db: Session, caller: CallerInfo, printer_id: uuid.UUID) -> Printer:
    p = db.get(Printer, printer_id)
    if p is None or not p.active:
        raise PrinterNotFoundError
    try:
        require_owner(db, p.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise PrinterNotFoundError from exc
    return p


def _taken(db: Session, catalog_id: uuid.UUID, address: str, port: int) -> bool:
    return (
        db.scalar(
            select(Printer.id).where(
                Printer.catalog_id == catalog_id,
                Printer.active,
                Printer.address == address,
                Printer.port == port,
            )
        )
        is not None
    )


def _audit(db: Session, caller: CallerInfo, p: Printer, action: str) -> None:
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=p.catalog_id,
        action=action,
        target_type="printer",
        target_id=p.id,
        details={"name": p.name, "address": p.address},
    )


def add_printer(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, body: PrinterIn
) -> PrinterOut:
    """Add a printer by its address. Owner."""
    require_owner(db, catalog_id, caller.user)
    port = body.port or (
        bambu.PORT if body.kind is PrinterKind.BAMBU else moonraker.PORT
    )
    if _taken(db, catalog_id, body.address, port):
        raise PrinterExistsError
    p = Printer(
        catalog_id=catalog_id,
        name=(body.name or "").strip() or body.address,
        kind=body.kind,
        address=body.address,
        port=port,
        credentials=crypto.encrypt(body.api_key) if body.api_key else None,
        nozzles=[],
    )
    db.add(p)
    db.flush()
    _audit(db, caller, p, "printer.add")
    db.commit()
    return _out(p)


def change_printer(
    db: Session, caller: CallerInfo, printer_id: uuid.UUID, body: PrinterPatch
) -> PrinterOut:
    """Rename a printer, or say where it is now. Owner."""
    p = _owned(db, caller, printer_id)
    if body.name:
        p.name = body.name.strip() or p.name
    if body.address and body.address != p.address:
        if _taken(db, p.catalog_id, body.address, p.port):
            raise PrinterExistsError
        p.address = body.address
        p.status = p.status_at = p.contact_error = None
    if "api_key" in body.model_fields_set:
        p.credentials = crypto.encrypt(body.api_key) if body.api_key else None
        p.contact_error = None
    _audit(db, caller, p, "printer.edit")
    db.commit()
    return _out(p)


def remove_printer(db: Session, caller: CallerInfo, printer_id: uuid.UUID) -> None:
    """Forget a printer, its credentials first. Owner."""
    p = _owned(db, caller, printer_id)
    busy = db.scalar(
        select(PrintJob.id).where(
            PrintJob.printer_id == p.id, PrintJob.status.in_(RUNNING)
        )
    )
    if busy is not None:
        raise PrinterBusyError
    for job in db.scalars(
        select(PrintJob).where(
            PrintJob.printer_id == p.id, PrintJob.status == PrintStatus.QUEUED
        )
    ):
        job.status = PrintStatus.CANCELLED
        job.finished_at = utcnow()
    p.active = False
    p.credentials = p.certificate = None
    _audit(db, caller, p, "printer.remove")
    db.commit()


def _scan_out(db: Session, scan: PrinterScan) -> ScanOut:
    return ScanOut(
        id=scan.id,
        status=scan.status.value,
        error=scan.error,
        found=[
            FoundPrinter(
                **f, added=_taken(db, scan.catalog_id, f["address"], f["port"])
            )
            for f in scan.found
        ],
    )


def start_scan(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> ScanOut:
    """Ask the bridge to look for printers. Owner."""
    require_owner(db, catalog_id, caller.user)
    going = db.scalar(
        select(PrinterScan).where(
            PrinterScan.catalog_id == catalog_id,
            PrinterScan.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
            PrinterScan.created_at > utcnow() - dt.timedelta(minutes=2),
        )
    )
    if going is None:
        going = PrinterScan(
            catalog_id=catalog_id, requested_by_user_id=caller.user.id, found=[]
        )
        db.add(going)
        db.commit()
    return _scan_out(db, going)


def get_scan(db: Session, caller: CallerInfo, scan_id: uuid.UUID) -> ScanOut:
    """A scan, to poll. Owner."""
    scan = db.get(PrinterScan, scan_id)
    if scan is None:
        raise PrinterNotFoundError
    try:
        require_owner(db, scan.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise PrinterNotFoundError from exc
    return _scan_out(db, scan)


def member_printer(db: Session, caller: CallerInfo, printer_id: uuid.UUID) -> Printer:
    """A printer of one of the caller's catalogs."""
    p = db.get(Printer, printer_id)
    if p is None or not p.active:
        raise PrinterNotFoundError
    try:
        require_member(db, p.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise PrinterNotFoundError from exc
    return p


def picture(db: Session, caller: CallerInfo, printer_id: uuid.UUID) -> bytes:
    """The picture of what a printer is printing, if its file has one. Member."""
    p = member_printer(db, caller, printer_id)
    if p.picture is None:
        raise PrinterNotFoundError
    return p.picture
