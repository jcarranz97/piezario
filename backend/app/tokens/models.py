"""Personal API tokens (FR-285, FR-286)."""

import datetime as dt
import uuid

from sqlalchemy import DateTime, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.audit_log.models import ActionChannel
from app.database import Base
from app.models import pg_enum, utcnow


class ApiToken(Base):
    """A token that acts as its user. The token itself is not kept."""

    __tablename__ = "api_tokens"
    __table_args__ = (
        Index("api_token_hash", "token_hash", unique=True),
        Index(
            "idx_api_tokens_user",
            "user_id",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Its first characters, to tell it in a list.
    prefix: Mapped[str] = mapped_column(String(12), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # What it is for: ``cli`` or ``mcp``, and how its writes are audited.
    channel: Mapped[ActionChannel] = mapped_column(
        pg_enum(ActionChannel, "action_channel"), nullable=False
    )
    last_used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
