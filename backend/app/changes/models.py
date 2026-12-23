"""Every change of a project, and its releases (FR-326, FR-327)."""

import datetime as dt
import enum
import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.audit_log.models import ActionChannel
from app.database import Base
from app.imports.kinds import FileKind
from app.models import pg_enum, utcnow


class ChangeEvent(enum.StrEnum):
    """What made a change. The web puts it into words when none were given."""

    FIRST = "first"  # what it held when changes began
    IMPORT = "import"
    CREATE = "create"
    README = "readme"
    PRICE = "price"
    UPLOAD = "upload"
    DELETE = "delete"
    SLICE = "slice"
    MOVE = "move"
    PUSH = "push"
    RESTORE = "restore"
    RESTORE_FILE = "restore_file"  # some of an old version, not all of it


class ProjectChange(Base):
    """One change of a project the server owns.

    Never changed, but for its description, its ``kept`` mark and what a
    purge says of it.
    """

    __tablename__ = "project_changes"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="project_change_number"),
        CheckConstraint("number >= 1", name="project_change_from_one"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    # Where the project was then.
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    event: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    channel: Mapped[ActionChannel] = mapped_column(
        pg_enum(ActionChannel, "action_channel"), nullable=False
    )
    restored_from: Mapped[int | None] = mapped_column(Integer)
    # A purge passes it by (FR-330).
    kept: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    purged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ProjectRelease(Base):
    """A change made the one everybody uses. Never changed, but its notes."""

    __tablename__ = "project_releases"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="project_release_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    # The number of the change it is.
    change: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    channel: Mapped[ActionChannel] = mapped_column(
        pg_enum(ActionChannel, "action_channel"), nullable=False
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ProjectChangeFile(Base):
    """One file of a change. Every change lists all of them."""

    __tablename__ = "project_change_files"
    __table_args__ = (
        # Whether any change still needs some bytes.
        Index(
            "idx_change_files_key",
            "storage_key",
            postgresql_where=text("NOT purged"),
        ),
    )

    change_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("project_changes.id"), primary_key=True
    )
    rel_path: Mapped[str] = mapped_column(String(700), primary_key=True)
    kind: Mapped[FileKind] = mapped_column(
        pg_enum(FileKind, "file_kind"), nullable=False
    )
    is_output: Mapped[bool] = mapped_column(Boolean, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    renamed_from: Mapped[str | None] = mapped_column(String(700))
    purged: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
