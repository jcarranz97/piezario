"""The append-only audit log (FR-186)."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models import utcnow


class ActionChannel(enum.StrEnum):
    """Where an audited change came from."""

    WEB = "web"
    MCP = "mcp"
    SYNC = "sync"
    SYSTEM = "system"


class AuditLog(Base):
    """One consequential action. Never edited, never deleted.

    Deliberately not a ``BaseModel``: no ``active``, no ``updated_at``.
    """

    __tablename__ = "audit_log"
    __table_args__ = (
        Index("idx_audit_catalog_time", "catalog_id", "created_at"),
        Index("idx_audit_target", "target_type", "target_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    channel: Mapped[ActionChannel] = mapped_column(
        Enum(
            ActionChannel,
            name="action_channel",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )
    # Becomes a foreign key to catalogs once that table exists (Phase 1).
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[str] = mapped_column(String(60), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    details: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
