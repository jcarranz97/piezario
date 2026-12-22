"""One row per ``.3mf`` file: what its slicer recorded, read once."""

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models import utcnow


class SliceSummary(Base):
    """Grams, seconds and filaments from ``Metadata/slice_info.config``.

    A row exists once the file has been read, whatever it held:
    ``sliced`` false means the project was saved before slicing, and
    ``error`` set means the file could not be read. Either way it is not
    read again — the file is never re-opened to render a page (NFR-004).
    """

    __tablename__ = "slice_summaries"
    __table_args__ = (
        CheckConstraint(
            "seconds IS NULL OR seconds >= 0", name="slice_seconds_non_negative"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("project_files.id"), nullable=False, unique=True
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    sliced: Mapped[bool] = mapped_column(Boolean, nullable=False)
    plates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    grams: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    seconds: Mapped[int | None] = mapped_column(Integer)
    printer: Mapped[str | None] = mapped_column(String(200))
    nozzle: Mapped[str | None] = mapped_column(String(60))
    supports: Mapped[bool | None] = mapped_column(Boolean)
    # [{"slot": 1, "type": "PLA", "grams": 12.4, "metres": 4.1, "color": "#F5C542"}]
    # and "filament_id", the inventory's, when it was saved from the Lab.
    filaments: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
