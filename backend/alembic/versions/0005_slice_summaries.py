"""Slice summaries: what each sliced .3mf says it weighs and takes.

Revision ID: 0005_slice_summaries
Revises: 0004_uploads
Create Date: 2026-12-20 23:45:36.438567
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_slice_summaries"
down_revision: str | None = "0004_uploads"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "slice_summaries",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("project_file_id", sa.UUID(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("sliced", sa.Boolean(), nullable=False),
        sa.Column("plates", sa.Integer(), nullable=False),
        sa.Column("grams", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("seconds", sa.Integer(), nullable=True),
        sa.Column("printer", sa.String(length=200), nullable=True),
        sa.Column("nozzle", sa.String(length=60), nullable=True),
        sa.Column("supports", sa.Boolean(), nullable=True),
        sa.Column("filaments", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "seconds IS NULL OR seconds >= 0", name="slice_seconds_non_negative"
        ),
        sa.ForeignKeyConstraint(
            ["project_file_id"],
            ["project_files.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_file_id"),
    )
    op.create_index(
        op.f("ix_slice_summaries_content_hash"),
        "slice_summaries",
        ["content_hash"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_slice_summaries_content_hash"), table_name="slice_summaries")
    op.drop_table("slice_summaries")
