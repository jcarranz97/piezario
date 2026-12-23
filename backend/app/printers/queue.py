"""Sending plates to printers, and each printer's queue (FR-312 to FR-316).

This side only writes down what members ask for. The bridge does it, and
starts nothing unless the printer is free and its bed was said clear.
"""

import re
import unicodedata
import uuid
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import storage
from app.audit_log import service as audit
from app.catalogs.exceptions import CatalogNotFoundError
from app.changes import copies
from app.customizer.models import CustomizerRun, CustomizerRunFile
from app.dependencies import CallerInfo
from app.exceptions import AppExceptionError
from app.models import utcnow
from app.permissions import require_member
from app.printers import gcode
from app.printers.models import RUNNING, Printer, PrinterKind, PrintJob, PrintStatus
from app.printers.schemas import (
    CheckIn,
    CheckOut,
    Finding,
    PrintJobOut,
    SendIn,
    SlotOut,
)
from app.printers.service import PrinterNotFoundError, member_printer
from app.projects.models import Project, ProjectFile
from app.slicing.models import SliceJob, SliceJobFile
from app.users.models import User

HISTORY = 20
COOL_BED = 45  # °C; nothing printed here sticks to less


class SendRefusedError(AppExceptionError):
    """The plate cannot go to that printer as asked."""

    def __init__(self, findings: list[Finding]) -> None:
        super().__init__(
            "PRINT_REFUSED",
            "This cannot be sent to that printer as it is.",
            status_code=422,
            details={"findings": [f.model_dump() for f in findings]},
        )


class PrintJobNotFoundError(AppExceptionError):
    """No such print in the caller's catalogs."""

    def __init__(self) -> None:
        super().__init__("PRINT_NOT_FOUND", "No such print.", status_code=404)


class PrintStateError(AppExceptionError):
    """What was asked makes no sense for a print in that state."""

    def __init__(self) -> None:
        super().__init__(
            "PRINT_STATE", "The print is not in a state for that.", status_code=409
        )


# --------------------------------------------------------------------------
# Whether a plate can go to a printer.
# --------------------------------------------------------------------------


def _plate(
    db: Session, printer: Printer, slice_id: uuid.UUID, plate: int
) -> tuple[SliceJob, SliceJobFile, dict[str, Any]]:
    """A finished slice's plate, of the printer's own catalog."""
    job = db.get(SliceJob, slice_id)
    if job is None or job.catalog_id != printer.catalog_id or job.expired_at:
        raise PrintJobNotFoundError
    file = db.scalar(
        select(SliceJobFile).where(
            SliceJobFile.job_id == job.id,
            SliceJobFile.rel_path == f"plate_{plate}.gcode",
        )
    )
    plates = (job.summary or {}).get("per_plate") or []
    facts = next((p for p in plates if p.get("plate") == plate), None)
    if file is None or facts is None:
        raise PrintJobNotFoundError
    return job, file, facts


def _toolheads(printer: Printer) -> list[dict[str, Any]]:
    return list((printer.status or {}).get("toolheads") or [])


def _loaded(printer: Printer, tool: int) -> str | None:
    """The material a toolhead holds."""
    for t in _toolheads(printer):
        if t["tool"] == tool and t.get("filament"):
            return t["filament"].get("type")
    return None


def _distance(a: str | None, b: str | None) -> float:
    """How unlike two colours are; far for one that is not known."""
    if not a or not b:
        return 1000.0
    pairs = zip(bytes.fromhex(a[1:7]), bytes.fromhex(b[1:7]), strict=True)
    return sum((x - y) ** 2 for x, y in pairs) ** 0.5


def _same(a: object, b: object) -> bool:
    return str(a or "").strip().upper() == str(b or "").strip().upper()


def suggest(
    filaments: list[dict[str, Any]], toolheads: list[dict[str, Any]]
) -> dict[int, int]:
    """A toolhead for each slot: its material, then the nearest colour."""
    out: dict[int, int] = {}
    free = [t for t in toolheads if t.get("filament")]
    for f in filaments:
        slot = int(f["slot"])
        same = [t for t in free if _same(t["filament"].get("type"), f.get("type"))]
        if same:
            best = min(
                same, key=lambda t: _distance(t["filament"].get("color"), f["color"])
            )
            free.remove(best)
            out[slot] = int(best["tool"])
        else:
            out[slot] = slot if slot <= len(toolheads) else 1
    return out


def judge(  # noqa: C901 — one reason after another
    made: gcode.Made,
    printer: Printer,
    filaments: list[dict[str, Any]],
    tools: dict[int, int],
) -> list[Finding]:
    """What stands in the way, and what is worth a second look (FR-312)."""
    found: list[Finding] = []

    def say(level: Literal["refused", "warning"], code: str, **facts: object) -> None:
        found.append(
            Finding(level=level, code=code, facts={k: str(v) for k, v in facts.items()})
        )

    if not _same(made.printer_model, printer.model):
        say(
            "refused",
            "model",
            sliced=made.printer_model or "?",
            printer=printer.model or "?",
        )
    heads = {int(t["tool"]): t for t in _toolheads(printer)}
    if not heads:
        say("refused", "unknown_toolheads")
        return found
    for f in filaments:
        slot = int(f["slot"])
        tool = tools.get(slot)
        head = heads.get(tool or 0)
        if head is None:
            say("refused", "no_toolhead", slot=slot)
            continue
        if made.nozzle != head.get("nozzle"):
            say(
                "refused",
                "nozzle",
                tool=tool,
                sliced=made.nozzle,
                printer=head.get("nozzle"),
            )
        loaded = head.get("filament")
        if not loaded:
            say("refused", "empty", tool=tool)
        elif not _same(loaded.get("type"), f.get("type")):
            say(
                "warning",
                "material",
                tool=tool,
                sliced=f.get("type"),
                printer=loaded.get("type") or "?",
            )
    used = [tools.get(int(f["slot"])) for f in filaments]
    if len(set(used)) < len(used):
        say("warning", "shared")
    if made.bed is not None and made.bed < COOL_BED:
        say("warning", "cool_bed", bed=made.bed)
    return found


def _looked_at(
    db: Session, caller: CallerInfo, printer_id: uuid.UUID, body: CheckIn
) -> tuple[Printer, SliceJob, SliceJobFile, dict[str, Any], gcode.Made, CheckOut]:
    printer = member_printer(db, caller, printer_id)
    job, file, facts = _plate(db, printer, body.slice_id, body.plate)
    with storage.open_blob(file.storage_key) as handle:
        made = gcode.read(handle, file.size_bytes)
    filaments = facts.get("filaments") or []
    tools = suggest(filaments, _toolheads(printer)) | {
        slot: tool
        for slot, tool in body.tools.items()
        if any(int(f["slot"]) == slot for f in filaments)
    }
    out = CheckOut(
        slots=[
            SlotOut(
                slot=int(f["slot"]),
                tool=tools[int(f["slot"])],
                type=f.get("type"),
                color=f.get("color"),
                grams=f.get("grams"),
            )
            for f in filaments
        ],
        findings=judge(made, printer, filaments, tools),
    )
    return printer, job, file, facts, made, out


def check(
    db: Session, caller: CallerInfo, printer_id: uuid.UUID, body: CheckIn
) -> CheckOut:
    """Whether a plate can go to a printer, and how. Member."""
    return _looked_at(db, caller, printer_id, body)[-1]


# --------------------------------------------------------------------------
# The queue.
# --------------------------------------------------------------------------


def _filename(name: str, plate: int, job_id: uuid.UUID, kind: PrinterKind) -> str:
    """Readable on the printer's screen, and nobody else's."""
    plain = unicodedata.normalize("NFKD", name.rsplit(".", 1)[0])
    ascii_ = plain.encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9]+", "-", ascii_).strip("-")[:50] or "print"
    ending = "gcode.3mf" if kind is PrinterKind.BAMBU else "gcode"
    return f"{stem}-p{plate}-{job_id.hex[:8]}.{ending}"


def _to_send(
    db: Session, printer: Printer, sliced: SliceJob, plate: SliceJobFile
) -> SliceJobFile:
    """The file a printer takes: a plate's G-code, or a Bambu Lab the whole."""
    if printer.kind is not PrinterKind.BAMBU:
        return plate
    whole = db.scalar(
        select(SliceJobFile).where(
            SliceJobFile.job_id == sliced.id,
            SliceJobFile.rel_path.like("%.gcode.3mf"),
        )
    )
    if whole is None:
        raise PrintJobNotFoundError
    return whole


def _sliced_file(
    db: Session, slice_id: uuid.UUID | None
) -> tuple[Literal["project", "run"], uuid.UUID] | None:
    """The file behind a slice, if the Lab can still open it."""
    s = db.get(SliceJob, slice_id) if slice_id else None
    if s is None:
        return None
    if s.project_file_id:
        f = db.get(ProjectFile, s.project_file_id)
        project = db.get(Project, f.project_id) if f else None
        if f is not None and f.active and project is not None and project.active:
            return "project", f.id
    elif s.run_file_id:
        rf = db.get(CustomizerRunFile, s.run_file_id)
        run = db.get(CustomizerRun, rf.run_id) if rf else None
        if rf is not None and run is not None and run.expired_at is None:
            return "run", rf.id
    return None


def out(db: Session, job: PrintJob) -> PrintJobOut:
    """A print as the API shows it."""
    file = _sliced_file(db, job.slice_job_id)
    project = db.get(Project, job.project_id) if job.project_id else None
    user = db.get(User, job.requested_by_user_id) if job.requested_by_user_id else None
    return PrintJobOut(
        id=job.id,
        printer_id=job.printer_id,
        printer=db.get_one(Printer, job.printer_id).name,
        project_id=job.project_id,
        slice_id=job.slice_job_id,
        file_kind=file[0] if file else None,
        file_id=file[1] if file else None,
        project_path=project.path if project is not None and project.active else None,
        plate=job.plate,
        name=job.name,
        filename=job.filename,
        has_picture=job.has_picture,
        slots=[SlotOut.model_validate(s) for s in job.slots],
        estimated_seconds=job.estimated_seconds,
        status=job.status.value,
        command=job.command,
        error=job.error,
        requested_by=(user.display_name or user.username) if user else None,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        reported_seconds=job.reported_seconds,
    )


def _audit(
    db: Session, caller: CallerInfo, printer: Printer, action: str, **details: object
) -> None:
    audit.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=printer.catalog_id,
        action=action,
        target_type="printer",
        target_id=printer.id,
        details={"printer": printer.name, **details},
    )


def send(
    db: Session, caller: CallerInfo, printer_id: uuid.UUID, body: SendIn
) -> PrintJobOut:
    """Put a plate at the end of a printer's queue. Member."""
    printer, sliced, file, facts, made, seen = _looked_at(db, caller, printer_id, body)
    stops = [f for f in seen.findings if f.level == "refused"]
    if stops or (seen.findings and not body.accept_warnings):
        raise SendRefusedError(stops or seen.findings)
    last = db.scalar(
        select(func.max(PrintJob.position)).where(PrintJob.printer_id == printer.id)
    )
    job_id = uuid.uuid4()
    name = sliced.name or sliced.input_name
    names = facts.get("names") or []
    if (sliced.summary or {}).get("plates", 1) > 1 and names:
        name = f"{name} · {names[0]}"
    job = PrintJob(
        id=job_id,
        printer_id=printer.id,
        project_id=sliced.project_id,
        slice_job_id=sliced.id,
        plate=body.plate,
        name=name[:300],
        storage_key=_to_send(db, printer, sliced, file).storage_key,
        filename=_filename(name, body.plate, job_id, printer.kind),
        # With what each toolhead holds now, to notice if it is changed.
        slots=[
            s.model_dump() | {"loaded": _loaded(printer, s.tool)} for s in seen.slots
        ],
        options={
            "bed_level": body.bed_level,
            "flow_calibrate": body.flow_calibrate,
            "timelapse": body.timelapse,
            "nozzle": made.nozzle,
        },
        estimated_seconds=facts.get("seconds"),
        position=(last or 0) + 1,
        status=PrintStatus.QUEUED,
        picture=body.picture,
        requested_by_user_id=caller.user.id,
    )
    db.add(job)
    _audit(
        db,
        caller,
        printer,
        "print.queue",
        job=str(job_id),
        file=name,
        process=sliced.presets["process"]["name"],
        warnings=[f.code for f in seen.findings],
    )
    db.commit()
    return out(db, job)


def picture(db: Session, caller: CallerInfo, job_id: uuid.UUID) -> bytes:
    """A print's picture. Member."""
    job = db.get(PrintJob, job_id)
    if job is None:
        raise PrintJobNotFoundError
    try:
        # A printer since removed keeps its prints in the projects' history.
        printer = db.get_one(Printer, job.printer_id)
        require_member(db, printer.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise PrintJobNotFoundError from exc
    if job.picture is None:
        raise PrintJobNotFoundError
    return job.picture


def _job(
    db: Session, caller: CallerInfo, job_id: uuid.UUID
) -> tuple[PrintJob, Printer]:
    job = db.scalar(select(PrintJob).where(PrintJob.id == job_id).with_for_update())
    if job is None:
        raise PrintJobNotFoundError
    try:
        return job, member_printer(db, caller, job.printer_id)
    except PrinterNotFoundError as exc:
        raise PrintJobNotFoundError from exc


ALLOWED = {
    "pause": (PrintStatus.PRINTING,),
    "resume": (PrintStatus.PAUSED,),
    "cancel": (PrintStatus.PRINTING, PrintStatus.PAUSED),
}


def ask(db: Session, caller: CallerInfo, job_id: uuid.UUID, what: str) -> PrintJobOut:
    """Pause, resume or cancel a print; one still waiting just leaves. Member."""
    job, printer = _job(db, caller, job_id)
    if what == "cancel" and job.status is PrintStatus.QUEUED:
        job.status = PrintStatus.CANCELLED
        job.finished_at = utcnow()
    elif job.status in ALLOWED[what]:
        job.command = what
        job.error = None
    else:
        raise PrintStateError
    _audit(db, caller, printer, f"print.{what}", job=str(job.id), file=job.name)
    db.commit()
    return out(db, job)


def move(
    db: Session, caller: CallerInfo, job_id: uuid.UUID, direction: str
) -> PrintJobOut:
    """Let a waiting print go before or after its neighbour. Member."""
    job, printer = _job(db, caller, job_id)
    if job.status is not PrintStatus.QUEUED:
        raise PrintStateError
    waiting = list(
        db.scalars(
            select(PrintJob)
            .where(
                PrintJob.printer_id == printer.id,
                PrintJob.status == PrintStatus.QUEUED,
            )
            .order_by(PrintJob.position)
        )
    )
    at = waiting.index(job)
    to = at - 1 if direction == "up" else at + 1
    if 0 <= to < len(waiting):
        other = waiting[to]
        job.position, other.position = other.position, job.position
        _audit(db, caller, printer, "print.move", job=str(job.id), file=job.name)
        db.commit()
    return out(db, job)


def bed_clear(db: Session, caller: CallerInfo, printer_id: uuid.UUID) -> None:
    """A member's word that the bed is clear: the next print may start.

    Not while something is on it: the word would outlive that print.
    """
    printer = member_printer(db, caller, printer_id)
    db.refresh(printer, with_for_update=True)
    running = db.scalar(
        select(PrintJob.id).where(
            PrintJob.printer_id == printer.id, PrintJob.status.in_(RUNNING)
        )
    )
    state = (printer.status or {}).get("state")
    if running is not None or state in {"printing", "paused"}:
        raise PrintStateError
    printer.bed_clear = True
    _audit(db, caller, printer, "printer.bed_clear")
    db.commit()


def of_printer(db: Session, printer_id: uuid.UUID) -> list[PrintJobOut]:
    """What a printer is printing, then what waits, in order."""
    rows = db.scalars(
        select(PrintJob)
        .where(
            PrintJob.printer_id == printer_id,
            PrintJob.status.in_([*RUNNING, PrintStatus.QUEUED]),
        )
        .order_by((PrintJob.status == PrintStatus.QUEUED), PrintJob.position)
    )
    return [out(db, j) for j in rows]


def history(
    db: Session, caller: CallerInfo, printer_id: uuid.UUID
) -> list[PrintJobOut]:
    """What a printer has printed, the latest first. Member."""
    printer = member_printer(db, caller, printer_id)
    rows = db.scalars(
        select(PrintJob)
        .where(
            PrintJob.printer_id == printer.id,
            PrintJob.status.not_in([*RUNNING, PrintStatus.QUEUED]),
        )
        .order_by(PrintJob.finished_at.desc())
        .limit(HISTORY)
    )
    return [out(db, j) for j in rows]


def of_project(
    db: Session, caller: CallerInfo, project_id: uuid.UUID
) -> list[PrintJobOut]:
    """What was printed of a project, on any printer. Member (FR-316)."""
    project = db.get(Project, project_id)
    if project is None or not project.active:
        raise PrintJobNotFoundError
    try:
        require_member(db, project.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise PrintJobNotFoundError from exc
    rows = db.scalars(
        select(PrintJob)
        .where(
            PrintJob.project_id.in_(copies.family(db, project)),
            PrintJob.status.not_in([*RUNNING, PrintStatus.QUEUED]),
        )
        .order_by(PrintJob.finished_at.desc())
        .limit(HISTORY)
    )
    return [out(db, j) for j in rows]
