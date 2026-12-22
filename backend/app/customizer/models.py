"""Customizer runs and the files they produced (FR-276 to FR-279).

Generated files have their own table rather than rows in
``project_files``: they are not catalog content, and keeping them apart
means no listing, sync, archive or price can pick one up by accident.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.audit_log.models import ActionChannel
from app.database import Base
from app.jobs.models import JobStatus
from app.models import pg_enum, utcnow


class CustomizerRun(Base):
    """One generation: its parameters, its outcome, its files."""

    __tablename__ = "customizer_runs"
    __table_args__ = (
        Index(
            "customizer_run_cache_done",
            "cache_key",
            unique=True,
            postgresql_where=text("status = 'done' AND expired_at IS NULL"),
        ),
        Index("idx_customizer_runs_project_time", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    channel: Mapped[ActionChannel] = mapped_column(
        pg_enum(ActionChannel, "action_channel"), nullable=False
    )
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # What a member calls it, to tell it from the others.
    name: Mapped[str | None] = mapped_column(String(120))
    argv: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    runtime: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        pg_enum(JobStatus, "run_status"), nullable=False, default=JobStatus.QUEUED
    )
    error: Mapped[str | None] = mapped_column(Text)
    # While running: preparing, starting, generating or saving.
    stage: Mapped[str | None] = mapped_column(String(20))
    log_tail: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_downloaded_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # Set when the files were removed (FR-279); the params remain.
    expired_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class CustomizerRunFile(Base):
    """One file a run wrote, stored by content hash."""

    __tablename__ = "customizer_run_files"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customizer_runs.id"), nullable=False, index=True
    )
    # Relative to the project folder: "out/dogcup.3mf".
    rel_path: Mapped[str] = mapped_column(String(700), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)

    @property
    def name(self) -> str:
        """The last path segment."""
        return self.rel_path.rsplit("/", 1)[-1]
