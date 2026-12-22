"""Slicer versions, slices and the files they produced (FR-299 - FR-319)."""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.audit_log.models import ActionChannel
from app.database import Base
from app.jobs.models import JobStatus
from app.models import pg_enum, utcnow


class SlicerStatus(enum.StrEnum):
    """Where an installed version is in its life (FR-319)."""

    INSTALLING = "installing"
    TESTING = "testing"
    INSTALLED = "installed"
    ACTIVE = "active"
    FAILED = "failed"
    REMOVED = "removed"


class SlicerVersion(Base):
    """One release of one slicer, unpacked into the file store."""

    __tablename__ = "slicer_versions"
    __table_args__ = (
        Index(
            "slicer_version_one_active",
            "family",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "slicer_version_unique",
            "family",
            "version",
            unique=True,
            postgresql_where=text("status <> 'removed' AND status <> 'failed'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    family: Mapped[str] = mapped_column(String(30), nullable=False)
    version: Mapped[str] = mapped_column(String(60), nullable=False)
    # The upstream release and the file taken from it.
    release_url: Mapped[str | None] = mapped_column(String(500))
    source_url: Mapped[str | None] = mapped_column(String(1000))
    # Computed while downloading; checked against upstream's when published.
    sha256: Mapped[str | None] = mapped_column(String(64))
    upstream_sha256: Mapped[str | None] = mapped_column(String(64))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[SlicerStatus] = mapped_column(
        pg_enum(SlicerStatus, "slicer_status"),
        nullable=False,
        default=SlicerStatus.INSTALLING,
    )
    stage: Mapped[str | None] = mapped_column(String(40))
    # The reference slice: seconds, grams, and anything that went wrong.
    test_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    installed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    installed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    activated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def folder(self) -> str:
        """Where it is unpacked, relative to MEDIA_ROOT."""
        return f"slicers/{self.family}/{self.version}"


class SliceJob(Base):
    """One slice of one file with one set of presets (FR-300 - FR-303)."""

    __tablename__ = "slice_jobs"
    __table_args__ = (
        Index(
            "slice_job_cache_done",
            "cache_key",
            unique=True,
            postgresql_where=text("status = 'done' AND expired_at IS NULL"),
        ),
        Index("idx_slice_jobs_catalog_time", "catalog_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Null only for an install's reference slice.
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id")
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id")
    )
    # What was sliced: a project's file or a customizer run's.
    project_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("project_files.id")
    )
    run_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customizer_run_files.id")
    )
    input_name: Mapped[str] = mapped_column(String(300), nullable=False)
    # What a member calls it, to tell it from the others.
    name: Mapped[str | None] = mapped_column(String(120))
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    channel: Mapped[ActionChannel] = mapped_column(
        pg_enum(ActionChannel, "action_channel"), nullable=False
    )
    family: Mapped[str] = mapped_column(String(30), nullable=False)
    slicer_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("slicer_versions.id"), nullable=False
    )
    # {"machine": ref, "process": ref, "filaments": [ref, …]} with the names
    # they had, so the result can say what it was sliced with.
    presets: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    plate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[JobStatus] = mapped_column(
        pg_enum(JobStatus, "run_status"), nullable=False, default=JobStatus.QUEUED
    )
    stage: Mapped[str | None] = mapped_column(String(20))
    error: Mapped[str | None] = mapped_column(Text)
    log_tail: Mapped[str | None] = mapped_column(Text)
    # What the slicer recorded: seconds, grams, filaments per slot, plates.
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    expired_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    @property
    def spools(self) -> dict[int, str]:
        """The inventory filament's id given to each slot that has one."""
        return {
            slot: str(preset["spool"]["filament_id"])
            for slot, preset in enumerate(self.presets.get("filaments") or [], 1)
            if isinstance(preset, dict) and preset.get("spool")
        }


class SliceJobFile(Base):
    """One file a slice produced, stored by content hash."""

    __tablename__ = "slice_job_files"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("slice_jobs.id"), nullable=False, index=True
    )
    rel_path: Mapped[str] = mapped_column(String(700), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)

    @property
    def name(self) -> str:
        """The last path segment."""
        return self.rel_path.rsplit("/", 1)[-1]


class CatalogPresetChoice(Base):
    """The slicer presets a catalog shows in its Lab, per slicer family.

    The slicers ship hundreds of printers and thousands of presets; a
    catalog lists the few it uses. Absent, or a kind left empty, means
    none of the slicer's own presets are offered: the catalog's
    ``profiles/`` presets always are. Names are system preset names,
    matched through renames, so a choice survives a slicer upgrade.
    """

    __tablename__ = "catalog_preset_choices"

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), primary_key=True
    )
    family: Mapped[str] = mapped_column(String(30), primary_key=True)
    machines: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    processes: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    filaments: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    # What a file starts with when it names none: the slicer's or the
    # catalog's own, by name.
    default_process: Mapped[str | None] = mapped_column(String(400))
    default_filament: Mapped[str | None] = mapped_column(String(400))
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class ProjectPresetDefaults(Base):
    """The presets a project's files start with, per slicer family.

    They come before what the file itself names and before the catalog's
    defaults: somebody chose them for this project. Filaments are by
    slot, as a two-material print needs a different one in each.
    """

    __tablename__ = "project_preset_defaults"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), primary_key=True
    )
    family: Mapped[str] = mapped_column(String(30), primary_key=True)
    process: Mapped[str | None] = mapped_column(String(400))
    # Slot number, as text, to preset name.
    filaments: Mapped[dict[str, str]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    # Process settings its files are sliced with, over the preset's.
    changes: Mapped[dict[str, str]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class SlicePrint(Base):
    """One time a slice was printed, as a member noted it."""

    __tablename__ = "slice_prints"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("slice_jobs.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    printed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class SliceComment(Base):
    """What a member wants remembered about a slice."""

    __tablename__ = "slice_comments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("slice_jobs.id"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
