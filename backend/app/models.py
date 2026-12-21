"""The shared model base: surrogate id, timestamps, soft-delete flag."""

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Enum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utcnow() -> datetime:
    """Timezone-aware now, so no naive datetime reaches the database."""
    return datetime.now(UTC)


def pg_enum(cls: type[enum.Enum], name: str) -> Enum:
    """A PostgreSQL enum storing the members' values, not their names."""
    return Enum(cls, name=name, values_callable=lambda e: [m.value for m in e])


class BaseModel(Base):
    """Abstract base supplying id, timestamps, and the soft-delete flag.

    Nothing user-created is ever hard-deleted (NFR-018): removal sets
    ``active`` to false.
    """

    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
