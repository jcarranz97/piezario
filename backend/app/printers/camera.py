"""Watching a printer through its camera (FR-320).

Members ask here and the bridge does the looking, as only it may reach a
printer. Each picture asked for keeps the camera wanted a few seconds
more; once nobody asks, the bridge stops fetching and drops the last one.
"""

import datetime as dt
import logging
import threading
import time
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.dependencies import CallerInfo
from app.exceptions import AppExceptionError
from app.models import utcnow
from app.printers import bambu, moonraker
from app.printers.common import PrinterError
from app.printers.models import Printer, PrinterFrame, PrinterKind
from app.printers.service import member_printer
from app.sources import crypto

logger = logging.getLogger(__name__)

WANTED = dt.timedelta(seconds=15)
FRESH = dt.timedelta(seconds=10)  # an older picture is not of now
EVERY = 1.0  # seconds between pictures
AWAKE = 60.0  # seconds after which the camera is asked to go on
IDLE = 0.5  # seconds between checks for somebody watching


class CameraError(AppExceptionError):
    """The printer gives no picture."""

    def __init__(self, said: str) -> None:
        super().__init__("CAMERA_UNAVAILABLE", said, status_code=503)


def look(db: Session, caller: CallerInfo, printer_id: uuid.UUID) -> bytes | None:
    """The latest picture, None while the camera wakes. Member."""
    printer = member_printer(db, caller, printer_id)
    now = utcnow()
    frame = db.get(PrinterFrame, printer.id)
    if frame is None or frame.wanted_until < now + WANTED / 2:
        until = {"wanted_until": now + WANTED}
        db.execute(
            insert(PrinterFrame)
            .values(printer_id=printer.id, **until)
            .on_conflict_do_update(index_elements=["printer_id"], set_=until)
        )
        db.commit()
        frame = db.get_one(PrinterFrame, printer.id, populate_existing=True)
    if frame.error:
        raise CameraError(frame.error)
    if frame.image is None or frame.taken_at is None or now - frame.taken_at > FRESH:
        return None
    return frame.image


class Watcher:
    """The bridge's side: fetches pictures of the printers being watched."""

    def __init__(self) -> None:
        self._woken: dict[uuid.UUID, float] = {}

    def round(self, db: Session) -> bool:
        """One picture of each printer watched. False when there is none."""
        now = utcnow()
        for old in db.scalars(
            select(PrinterFrame).where(
                PrinterFrame.wanted_until < now,
                PrinterFrame.image.is_not(None) | PrinterFrame.error.is_not(None),
            )
        ):
            old.image = old.taken_at = old.error = None
            self._woken.pop(old.printer_id, None)
        db.commit()
        ids = db.scalars(
            select(PrinterFrame.printer_id)
            .join(Printer, Printer.id == PrinterFrame.printer_id)
            .where(PrinterFrame.wanted_until >= now, Printer.active)
        ).all()
        for printer_id in ids:
            self._picture(db, printer_id)
        return bool(ids)

    def _snapmaker(
        self, printer_id: uuid.UUID, address: str, port: int, key: str | None
    ) -> bytes | None:
        woken = self._woken.get(printer_id)
        if woken is None or time.monotonic() - woken > AWAKE:
            moonraker.wake_camera(address, port, key)
            self._woken[printer_id] = time.monotonic()
        with moonraker.connect(address, port, key) as client:
            return moonraker.picture(client)

    def _picture(self, db: Session, printer_id: uuid.UUID) -> None:
        p = db.get_one(Printer, printer_id)
        key = crypto.decrypt(p.credentials) if p.credentials else None
        address, port, kind, pem = p.address, p.port, p.kind, p.certificate
        db.commit()  # nothing held while the printer is asked
        image, error = None, None
        try:
            if kind is PrinterKind.BAMBU:
                # Without its certificate it has not been met yet.
                image = bambu.picture(address, key, pem) if key and pem else None
            else:
                image = self._snapmaker(printer_id, address, port, key)
        except PrinterError as exc:
            self._woken.pop(printer_id, None)
            error = str(exc)
        frame = db.get_one(PrinterFrame, printer_id, populate_existing=True)
        frame.error = error
        if image is not None:
            frame.image, frame.taken_at = image, utcnow()
        db.commit()


def watch(stop: threading.Event) -> None:
    """Fetch pictures until told to stop. Runs in a thread of the bridge."""
    watcher = Watcher()
    while not stop.is_set():
        busy = False
        began = time.monotonic()
        try:
            with SessionLocal() as db:
                busy = watcher.round(db)
        except Exception:
            logger.exception("camera round failed")
        pause = EVERY if busy else IDLE
        stop.wait(max(0.1, pause - (time.monotonic() - began)))
