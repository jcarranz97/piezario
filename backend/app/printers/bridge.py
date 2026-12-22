"""The one process that talks to printers (NFR-025).

It asks every printer how it is every couple of seconds and writes the
answer to the printer's row, prints what is queued (``printing``), and
looks for new printers when an owner asks. A thread of its own fetches
what a printer's camera sees while somebody watches (``camera``).
Run as ``python -m app.printers.bridge``, one replica.
"""

import datetime as dt
import ipaddress
import logging
import signal
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from types import FrameType
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.jobs.models import JobStatus
from app.jobs.worker import wait_for_schema
from app.models import utcnow
from app.printers import camera, moonraker, printing
from app.printers.models import Printer, PrinterScan, PrintJob
from app.printers.schemas import PICTURE_BYTES
from app.sources import crypto

logger = logging.getLogger(__name__)

EVERY = 2.0  # seconds between looks at a printer
KNOCK = 0.6  # seconds to wait for a port when scanning
SCAN_HOSTS = 1024  # addresses a scan will try at most
IDENTIFY_EVERY = dt.timedelta(minutes=10)


@dataclass(frozen=True)
class Target:
    """What is needed to ask one printer, outside any session."""

    id: uuid.UUID
    address: str
    port: int
    api_key: str | None
    identify: bool


@dataclass(frozen=True)
class Answer:
    """What it said, or why it said nothing."""

    target: Target
    status: dict[str, Any] | None = None
    identity: moonraker.Identity | None = None
    error: str | None = None


class Estimates:
    """How long each file being printed should take, asked for once."""

    def __init__(self) -> None:
        self._known: dict[uuid.UUID, tuple[str, int | None]] = {}

    def of(self, target: Target, client: Any, job: str) -> int | None:  # noqa: ANN401
        """The slicer's estimate for the file a printer is printing."""
        known = self._known.get(target.id)
        if known is None or known[0] != job:
            known = (job, moonraker.estimated_seconds(client, job))
            self._known[target.id] = known
        return known[1]


def ask(target: Target, estimates: Estimates) -> Answer:
    """One look at one printer. Never raises."""
    try:
        with moonraker.connect(target.address, target.port, target.api_key) as client:
            identity = moonraker.identify(client) if target.identify else None
            status = moonraker.read_status(client)
            total = (
                estimates.of(target, client, status["job"]) if status["job"] else None
            )
            status["remaining"] = (
                round(total * (1 - status["progress"]))
                if total
                and status["progress"] is not None
                and status["state"] in {"printing", "paused"}
                else None
            )
            return Answer(target, status, identity)
    except moonraker.PrinterError as exc:
        return Answer(target, error=str(exc))
    except Exception:
        logger.exception("printer %s", target.id)
        return Answer(target, error="Reading the printer failed.")


def targets(db: Session, identified: dict[uuid.UUID, dt.datetime]) -> list[Target]:
    """The printers to ask."""
    now = utcnow()
    out: list[Target] = []
    for p in db.scalars(select(Printer).where(Printer.active)):
        last = identified.get(p.id)
        out.append(
            Target(
                p.id,
                p.address,
                p.port,
                crypto.decrypt(p.credentials) if p.credentials else None,
                # A nozzle can be changed at any time; ask now and then.
                p.model is None or last is None or now - last > IDENTIFY_EVERY,
            )
        )
    return out


def record(db: Session, answer: Answer) -> None:
    """Write down what a printer said."""
    p = db.get(Printer, answer.target.id)
    if p is None or not p.active or p.address != answer.target.address:
        return  # removed or moved while it was being asked
    p.contact_error = answer.error
    if answer.status is not None:
        p.status = answer.status
        p.status_at = utcnow()
    if answer.identity is not None:
        i = answer.identity
        if p.model is None and p.name == p.address:
            p.name = i.name[:120]  # nobody gave it a name: its own
        p.model, p.serial = i.model[:120], i.serial
        p.firmware, p.nozzles = i.firmware, i.nozzles


def look_at_file(
    db: Session, client: httpx.Client, p: Printer, job: str | None
) -> None:
    """Keep the picture of a file sent from elsewhere, asked for once."""
    if job is None or p.picture_of == job:
        return
    ours = db.scalar(
        select(PrintJob.id).where(PrintJob.printer_id == p.id, PrintJob.filename == job)
    )
    p.picture = None if ours else moonraker.thumbnail(client, job, PICTURE_BYTES)
    p.picture_of = job
    db.commit()


def tend(db: Session, answer: Answer) -> None:
    """Follow or start the printer's prints, after a look at it."""
    p = db.get(Printer, answer.target.id)
    if p is None or not p.active or answer.status is None:
        return
    t = answer.target
    try:
        with moonraker.connect(t.address, t.port, t.api_key) as client:
            printing.attend(db, client, p, answer.status)
            look_at_file(db, client, p, answer.status["job"])
    except moonraker.PrinterError as exc:
        db.rollback()
        logger.warning("printer %s: %s", t.id, exc)


def _open(address: str) -> bool:
    with socket.socket() as s:
        s.settimeout(KNOCK)
        return s.connect_ex((address, moonraker.PORT)) == 0


def look_around(subnets: list[str], pool: ThreadPoolExecutor) -> list[dict[str, Any]]:
    """Every Moonraker printer on the given subnets."""
    hosts = [
        str(ip) for net in subnets for ip in ipaddress.IPv4Network(net, False).hosts()
    ][:SCAN_HOSTS]
    found: list[dict[str, Any]] = []
    for host, answers in zip(hosts, pool.map(_open, hosts), strict=True):
        if not answers:
            continue
        try:
            with moonraker.connect(host) as client:
                i = moonraker.identify(client)
        except moonraker.PrinterError:
            continue
        found.append(
            {
                "address": host,
                "port": moonraker.PORT,
                "name": i.name,
                "model": i.model,
                "nozzles": i.nozzles,
            }
        )
    return found


def run_scan(db: Session, pool: ThreadPoolExecutor) -> bool:
    """Run the oldest scan asked for. False when there is none."""
    scan = db.scalar(
        select(PrinterScan)
        .where(PrinterScan.status == JobStatus.QUEUED)
        .order_by(PrinterScan.created_at)
        .limit(1)
    )
    if scan is None:
        return False
    subnets = settings.PRINTER_SUBNETS
    if not subnets:
        scan.status = JobStatus.FAILED
        scan.error = "No network to look in is configured. Add it by its address."
    else:
        scan.status = JobStatus.RUNNING
        db.commit()
        try:
            scan.found = look_around(subnets, pool)
            scan.status = JobStatus.DONE
        except Exception:
            logger.exception("scan %s", scan.id)
            scan.status = JobStatus.FAILED
            scan.error = "Looking for printers failed."
    scan.finished_at = utcnow()
    db.commit()
    return True


def main() -> None:
    """Loop until SIGTERM."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stopping = False

    def stop(_sig: int, _frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    wait_for_schema(lambda: stopping)
    logger.info("printer bridge started")
    unwatch = threading.Event()
    watching = threading.Thread(target=camera.watch, args=(unwatch,), daemon=True)
    watching.start()
    estimates = Estimates()
    identified: dict[uuid.UUID, dt.datetime] = {}
    # Apart, so a scan of silent addresses does not hold up the status.
    with ThreadPoolExecutor(8) as askers, ThreadPoolExecutor(64) as knockers:
        while not stopping:
            began = time.monotonic()
            try:
                with SessionLocal() as db:
                    todo = targets(db, identified)
                for answer in askers.map(lambda t: ask(t, estimates), todo):
                    if answer.identity is not None:
                        identified[answer.target.id] = utcnow()
                    with SessionLocal() as db:
                        record(db, answer)
                        db.commit()
                        tend(db, answer)
                with SessionLocal() as db:
                    run_scan(db, knockers)
            except Exception:
                logger.exception("bridge round failed")
            time.sleep(max(0.0, EVERY - (time.monotonic() - began)))
    unwatch.set()
    watching.join(5)
    logger.info("printer bridge stopped")


if __name__ == "__main__":
    main()
