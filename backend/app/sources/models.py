"""A catalog's linked repository, and the history of its syncs."""

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models import BaseModel, pg_enum, utcnow


class ImportPart(enum.StrEnum):
    """What can be copied from a repository on its own (FR-324)."""

    PROJECTS = "projects"
    FONTS = "fonts"
    ICONS = "icons"
    PROFILES = "profiles"
    FILAMENTS = "filaments"
    SUPPLIES = "supplies"
    RATES = "rates"
    # The ignored and output folders.
    SETTINGS = "settings"


class SyncStatus(enum.StrEnum):
    """The outcome of a sync (FR-041)."""

    NEVER_RUN = "never_run"
    RUNNING = "running"
    OK = "ok"
    FAILED = "failed"


class SyncChangeKind(enum.StrEnum):
    """What a sync did to one project (FR-220)."""

    CREATED = "created"
    UPDATED = "updated"
    MOVED = "moved"
    SUSPECTED_MOVE = "suspected_move"
    ADOPTED = "adopted"  # a server-only project's folder reached the repository
    REMOVED = "removed"


class CatalogSource(BaseModel):
    """The GitHub repository behind a catalog. One live row per catalog."""

    __tablename__ = "catalog_sources"
    __table_args__ = (
        Index(
            "catalog_source_one_active",
            "catalog_id",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    repo_url: Mapped[str] = mapped_column(String(500), nullable=False)
    repo_full_name: Mapped[str] = mapped_column(String(300), nullable=False)
    branch: Mapped[str] = mapped_column(String(200), nullable=False, default="main")
    subdirectory: Mapped[str | None] = mapped_column(String(500))
    # What a copy into a hosted catalog brings; null is everything, as a
    # synced catalog always does.
    parts: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    # Encrypted with SOURCE_TOKEN_KEY; NULL for a public repository.
    token_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    token_expires_at: Mapped[dt.date | None] = mapped_column()
    sync_interval_minutes: Mapped[int | None] = mapped_column(Integer)
    last_commit_sha: Mapped[str | None] = mapped_column(String(64))
    last_synced_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[SyncStatus] = mapped_column(
        pg_enum(SyncStatus, "sync_status"), nullable=False, default=SyncStatus.NEVER_RUN
    )
    last_error: Mapped[str | None] = mapped_column(Text)

    def brings(self, part: ImportPart) -> bool:
        """Whether a sync of this source reads that part."""
        return self.parts is None or part.value in self.parts


class SyncRun(Base):
    """One sync attempt and its outcome."""

    __tablename__ = "sync_runs"
    __table_args__ = (Index("idx_sync_runs_catalog_time", "catalog_id", "started_at"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[SyncStatus] = mapped_column(
        pg_enum(SyncStatus, "sync_status"), nullable=False, default=SyncStatus.RUNNING
    )
    error: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(60))
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    stats: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False, default=dict)
    started_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class SyncChange(Base):
    """What one sync did to one project (FR-223)."""

    __tablename__ = "sync_changes"
    __table_args__ = (
        Index("idx_sync_changes_run", "sync_run_id"),
        Index(
            "idx_sync_changes_unresolved",
            "catalog_id",
            postgresql_where=text("resolved_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    sync_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sync_runs.id"), nullable=False
    )
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    kind: Mapped[SyncChangeKind] = mapped_column(
        pg_enum(SyncChangeKind, "sync_change_kind"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id")
    )
    previous_path: Mapped[str | None] = mapped_column(String(500))
    new_path: Mapped[str | None] = mapped_column(String(500))
    candidate_project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id")
    )
    match_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
