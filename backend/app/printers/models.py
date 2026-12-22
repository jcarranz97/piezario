"""The catalog's printers, as the bridge last saw them (FR-309 to FR-311)."""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.jobs.models import JobStatus
from app.models import BaseModel, pg_enum, utcnow


class PrinterKind(enum.StrEnum):
    """How a printer is spoken to."""

    MOONRAKER = "moonraker"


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
    model: Mapped[str | None] = mapped_column(String(120))
    serial: Mapped[str | None] = mapped_column(String(120))
    firmware: Mapped[str | None] = mapped_column(String(60))
    nozzles: Mapped[list[float]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # When it last answered, and why it did not since.
    status_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    contact_error: Mapped[str | None] = mapped_column(Text)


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
