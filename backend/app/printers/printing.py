"""Printing what is queued, one print at a time (FR-313, FR-315, FR-316).

Runs in the bridge, after each look at a printer. The rule above all
others: a print starts only on a printer that is free, whose bed a member
said is clear since the last thing was printed on it. That word is spent
the moment a print is about to start, whatever becomes of it, so nothing
that goes wrong here can lead to a second start.
"""

import datetime as dt
import logging
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit
from app.audit_log.models import ActionChannel
from app.models import utcnow
from app.printers.common import PrinterError, Voice
from app.printers.models import RUNNING, Printer, PrinterKind, PrintJob, PrintStatus
from app.slicing.models import SliceJob, SlicePrint

logger = logging.getLogger(__name__)

FREE = {"idle", "finished"}
BUSY = {"printing", "paused"}
# For a print just started to show as such. A Bambu Lab reads the file first.
SETTLE = {
    PrinterKind.MOONRAKER: dt.timedelta(seconds=30),
    PrinterKind.BAMBU: dt.timedelta(minutes=3),
}
LOOKS = 4  # at a printer that did not say whether it started
ENDINGS = {
    "completed": PrintStatus.FINISHED,
    "cancelled": PrintStatus.CANCELLED,
}


def attend(db: Session, voice: Voice, printer: Printer, status: dict[str, Any]) -> None:
    """Follow what is printing, or start what is next. Commits."""
    if status["state"] in BUSY:
        # Whoever sent it: there is something on the bed now.
        printer.bed_clear = False
    job = db.scalar(
        select(PrintJob).where(
            PrintJob.printer_id == printer.id, PrintJob.status.in_(RUNNING)
        )
    )
    if job is not None:
        _follow(db, voice, job, status, SETTLE[printer.kind])
        db.commit()
        return
    db.commit()
    if printer.bed_clear and status["state"] in FREE:
        _start_next(db, voice, printer, status)


# --------------------------------------------------------------------------
# A print going on.
# --------------------------------------------------------------------------


def _follow(
    db: Session,
    voice: Voice,
    job: PrintJob,
    status: dict[str, Any],
    settle: dt.timedelta,
) -> None:
    mine = status["job"] == job.filename
    if job.status is PrintStatus.UPLOADING and not (mine and status["state"] in BUSY):
        # Only seen when the bridge stopped half-way. Not started again:
        # nobody can tell from here what the printer made of it.
        _end(db, job, PrintStatus.FAILED, None, "Interrupted before it started.")
        return
    if job.command:
        what, job.command = job.command, None
        db.commit()  # once, even if this stops here
        try:
            voice.command(what)
            logger.info("print %s: %s", job.id, what)
        except PrinterError as exc:
            job.error = str(exc)
        return  # what came of it shows at the next look
    if mine and status["state"] in BUSY:
        job.status = PrintStatus(status["state"])
        if not job.options.get("seen"):
            job.options = job.options | {"seen": True}
        if job.started_at is None:
            _started(db, job)
        return
    seen = bool(job.options.get("seen"))
    settled = job.started_at is None or utcnow() - job.started_at > settle
    ended = voice.ending(job.filename, seen=seen)
    if ended is not None:
        how, seconds = ended
        final = ENDINGS.get(how, PrintStatus.FAILED)
        said = status.get("error") or f"The printer stopped it ({how})."
        _end(db, job, final, seconds, said if final is PrintStatus.FAILED else None)
    elif mine and status["state"] == "finished" and (seen or settled):
        took = utcnow() - job.started_at if job.started_at and seen else None
        seconds = int(took.total_seconds()) if took else None
        _end(db, job, PrintStatus.FINISHED, seconds, None)
    elif settled:
        _end(
            db,
            job,
            PrintStatus.FAILED,
            None,
            status.get("error") or "The printer is no longer printing it.",
        )


def _started(db: Session, job: PrintJob) -> None:
    """Note that a print began, once, in the audit log too (FR-315)."""
    job.started_at = utcnow()
    printer = db.get_one(Printer, job.printer_id)
    sliced = db.get(SliceJob, job.slice_job_id) if job.slice_job_id else None
    audit.record(
        db,
        # For whom; what started it is this bridge.
        actor_user_id=job.requested_by_user_id,
        channel=ActionChannel.SYSTEM,
        catalog_id=printer.catalog_id,
        action="print.start",
        target_type="printer",
        target_id=printer.id,
        details={
            "printer": printer.name,
            "job": str(job.id),
            "file": job.name,
            "process": sliced.presets["process"]["name"] if sliced else None,
            "toolheads": {str(s["slot"]): s["tool"] for s in job.slots},
        },
    )


def _end(
    db: Session,
    job: PrintJob,
    status: PrintStatus,
    seconds: int | None,
    error: str | None,
) -> None:
    job.status = status
    job.command = None
    job.error = error
    job.finished_at = utcnow()
    job.reported_seconds = seconds
    if status is PrintStatus.FINISHED and job.slice_job_id is not None:
        db.add(SlicePrint(job_id=job.slice_job_id, user_id=job.requested_by_user_id))
    logger.info("print %s %s", job.id, status.value)


# --------------------------------------------------------------------------
# The next one.
# --------------------------------------------------------------------------


def _changed(job: PrintJob, status: dict[str, Any]) -> str | None:
    """What is no longer as when the print was sent, if anything."""
    heads = {t["tool"]: t for t in status["toolheads"]}
    # One nozzle for all is a printer whose filaments sit in slots.
    word = "Slot" if status.get("nozzle") else "Toolhead"
    for slot in job.slots:
        tool = slot["tool"]
        head = heads.get(tool)
        if head is None:
            return f"The printer has no {word.lower()} {tool}."
        if head["nozzle"] != job.options.get("nozzle"):
            return f"{word} {tool} now has another nozzle ({head['nozzle']} mm)."
        if not head["filament"]:
            return f"{word} {tool} has no filament."
        if head["filament"]["type"] != slot.get("loaded"):
            return f"{word} {tool} now has another material."
    return None


def _start_next(
    db: Session, voice: Voice, printer: Printer, status: dict[str, Any]
) -> None:
    job = db.scalar(
        select(PrintJob)
        .where(PrintJob.printer_id == printer.id, PrintJob.status == PrintStatus.QUEUED)
        .order_by(PrintJob.position)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        db.rollback()
        return
    printer.bed_clear = False  # spent, before anything can go wrong
    job.error = _changed(job, status)
    if job.error:
        db.commit()  # it waits; somebody puts it right and says so again
        return
    job.status = PrintStatus.UPLOADING
    db.commit()
    logger.info("print %s: sending %s", job.id, job.filename)
    try:
        with storage.open_blob(job.storage_key) as source:
            sha = job.storage_key.rsplit("/", 1)[-1]
            voice.upload(source, job.filename, sha)
        now = voice.status()
        if now["state"] not in FREE:
            msg = "The printer started something else meanwhile."
            raise PrinterError(msg)
    except (PrinterError, OSError) as exc:
        # Nothing was started: back to its place.
        job.status = PrintStatus.QUEUED
        job.error = str(exc)
        db.commit()
        return
    try:
        voice.start(
            job.filename,
            job.plate,
            {int(s["slot"]): int(s["tool"]) for s in job.slots},
            job.options,
        )
    except PrinterError as exc:
        if not _started_anyway(voice, job.filename):
            _end(db, job, PrintStatus.FAILED, None, str(exc))
            db.commit()
            return
    job.status = PrintStatus.PRINTING
    _started(db, job)
    db.commit()


def _started_anyway(voice: Voice, filename: str) -> bool:
    """Whether a printer that did not say so is printing the file."""
    for look in range(LOOKS):
        if look:
            time.sleep(2)
        try:
            now = voice.status()
        except PrinterError:
            continue
        if now["job"] == filename and now["state"] in BUSY:
            return True
    return False
