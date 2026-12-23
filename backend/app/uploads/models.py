"""An upload in progress or finished: one file or one archive."""

import enum
import uuid
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models import BaseModel, pg_enum


class UploadStatus(enum.StrEnum):
    """Where an upload stands."""

    RECEIVING = "receiving"  # chunks still arriving (FR-054)
    PROCESSING = "processing"  # all bytes in; the worker is storing them
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Upload(BaseModel):
    """Bytes on their way to a project (FR-050).

    The bytes collect in a staging file under the file store, named by
    this row's id, so a dropped connection resumes from
    ``received_bytes``. Once complete, a job hashes them into the
    content-addressed store and attaches them to the project.
    """

    __tablename__ = "uploads"
    __table_args__ = (
        Index(
            "idx_uploads_receiving",
            "project_id",
            "created_by_user_id",
            postgresql_where=text("status = 'receiving'"),
        ),
    )

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("catalogs.id"), nullable=False
    )
    # None: bytes for a push, which will say whose they are (FR-333).
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id")
    )
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # Folder inside the project the files land in; "" is its root.
    target_dir: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # The sha256 the client computed before sending; checked on arrival.
    sha256: Mapped[str | None] = mapped_column(String(64))
    received_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[UploadStatus] = mapped_column(
        pg_enum(UploadStatus, "upload_status"),
        nullable=False,
        default=UploadStatus.RECEIVING,
    )
    error_code: Mapped[str | None] = mapped_column(String(60))
    error: Mapped[str | None] = mapped_column(Text)
    # {"files": [...], "replaced": [...], "skipped": [...]} once done.
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
