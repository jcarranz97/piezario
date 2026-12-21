"""Uploads: chunked, resumable transfers into a project.

Revision ID: 0004_uploads
Revises: 0003_projects_sources_jobs
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_uploads"
down_revision: str | None = "0003_projects_sources_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPLOAD_STATUS = postgresql.ENUM(
    "receiving",
    "processing",
    "done",
    "failed",
    "cancelled",
    name="upload_status",
    create_type=False,
)


def upgrade() -> None:
    UPLOAD_STATUS.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "uploads",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("catalog_id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("target_dir", sa.String(length=500), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("received_bytes", sa.BigInteger(), nullable=False),
        sa.Column("status", UPLOAD_STATUS, nullable=False),
        sa.Column("error_code", sa.String(length=60), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["catalog_id"], ["catalogs.id"]),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_uploads_receiving",
        "uploads",
        ["project_id", "created_by_user_id"],
        unique=False,
        postgresql_where=sa.text("status = 'receiving'"),
    )


def downgrade() -> None:
    op.drop_index(
        "idx_uploads_receiving",
        table_name="uploads",
        postgresql_where=sa.text("status = 'receiving'"),
    )
    op.drop_table("uploads")
    UPLOAD_STATUS.drop(op.get_bind(), checkfirst=True)
