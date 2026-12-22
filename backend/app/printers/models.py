"""The catalog's printers, as the bridge last saw them (FR-309 to FR-311)."""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.database import Base
from app.jobs.models import JobStatus
from app.models import BaseModel, pg_enum, utcnow


class PrinterKind(enum.StrEnum):
    """How a printer is spoken to."""

    MOONRAKER = "moonraker"
    BAMBU = "bambu"


class Printer(BaseModel):
    """One printer a catalog added.

    Its model, serial and nozzles are the printer's own word, filled in by
    the bridge when it first answers. The nozzles are a list because a
    printer with several toolheads need not have the same in each.
    """

    __tablename__ = "printers"
    __table_args__ = (Index("idx_printers_catalog", "catalog_id"),)

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[PrinterKind] = mapped_column(
        pg_enum(PrinterKind, "printer_kind"), nullable=False
    )
    address: Mapped[str] = mapped_column(String(45), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    # Encrypted; accepted by the API and never returned (NFR-026).
    credentials: Mapped[bytes | None] = mapped_column(LargeBinary)
    # A Bambu Lab printer's, kept from the first contact: whoever answers at
    # its address without it is not told the access code.
    certificate: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(120))
    serial: Mapped[str | None] = mapped_column(String(120))
    firmware: Mapped[str | None] = mapped_column(String(60))
    nozzles: Mapped[list[float]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # When it last answered, and why it did not since.
    status_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    contact_error: Mapped[str | None] = mapped_column(Text)
    # A member's word, given since the last print, that nothing is on the
    # bed. Any print takes it away; without it nothing is started (FR-313).
    bed_clear: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The file's own picture, of a print sent from elsewhere, and which file
    # was asked for one; it need not have any.
    picture: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    picture_of: Mapped[str | None] = mapped_column(Text)
    has_picture: Mapped[bool] = column_property(picture.is_not(None))


class PrintStatus(enum.StrEnum):
    """Where a print is."""

    QUEUED = "queued"
    UPLOADING = "uploading"
    PRINTING = "printing"
    PAUSED = "paused"
    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"


RUNNING = (PrintStatus.UPLOADING, PrintStatus.PRINTING, PrintStatus.PAUSED)


class PrintJob(Base):
    """A plate sent to a printer: waiting its turn, printing, or done."""

    __tablename__ = "print_jobs"
    __table_args__ = (
        Index("idx_print_jobs_printer", "printer_id", "status"),
        Index(
            "print_job_one_running",
            "printer_id",
            unique=True,
            postgresql_where=text("status IN ('uploading', 'printing', 'paused')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    printer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("printers.id"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id")
    )
    # The slice may be deleted once printed; the history stays.
    slice_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("slice_jobs.id", ondelete="SET NULL")
    )
    plate: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    # What it is called on the printer; told apart from everybody else's.
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    # [{"slot": 1, "tool": 1, "type": "PLA", "color": "#…", "grams": 2.1,
    #   "nozzle": 0.4}], the filaments the plate prints with.
    slots: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    estimated_seconds: Mapped[int | None] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[PrintStatus] = mapped_column(
        pg_enum(PrintStatus, "print_status"),
        nullable=False,
        default=PrintStatus.QUEUED,
    )
    # Asked for by a member and not done yet: pause, resume or cancel.
    command: Mapped[str | None] = mapped_column(String(10))
    error: Mapped[str | None] = mapped_column(Text)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    reported_seconds: Mapped[int | None] = mapped_column(Integer)
    # Drawn when it was sent, in the colours it is printed in.
    picture: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    has_picture: Mapped[bool] = column_property(picture.is_not(None))


class PrinterScan(Base):
    """A look around the network for printers, asked for by an owner."""

    __tablename__ = "printer_scans"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    status: Mapped[JobStatus] = mapped_column(
        pg_enum(JobStatus, "run_status"), nullable=False, default=JobStatus.QUEUED
    )
    found: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class PrinterFrame(Base):
    """The last picture from a printer's camera, while somebody watches."""

    __tablename__ = "printer_frames"
    __table_args__ = {"prefixes": ["UNLOGGED"]}  # noqa: RUF012 — SQLAlchemy's

    printer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("printers.id", ondelete="CASCADE"),
        primary_key=True,
    )
    wanted_until: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    image: Mapped[bytes | None] = mapped_column(LargeBinary)
    taken_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
