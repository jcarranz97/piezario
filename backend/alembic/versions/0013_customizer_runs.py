"""Customizer runs and their files (FR-276 to FR-279).

Revision ID: 0013_customizer_runs
Revises: 0012_customize_schema
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_customizer_runs"
down_revision: str | None = "0012_customize_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    channel = postgresql.ENUM(name="action_channel", create_type=False)
    status = postgresql.ENUM(name="run_status", create_type=False)
    op.create_table(
        "customizer_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("requested_by_user_id", sa.UUID(), nullable=True),
        sa.Column("channel", channel, nullable=False),
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("argv", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("runtime", sa.String(length=300), nullable=False),
        sa.Column("status", status, nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("log_tail", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "customizer_run_cache_done",
        "customizer_runs",
        ["cache_key"],
        unique=True,
        postgresql_where=sa.text("status = 'done' AND expired_at IS NULL"),
    )
    op.create_index(
        "idx_customizer_runs_project_time",
        "customizer_runs",
        ["project_id", "created_at"],
    )
    op.create_table(
        "customizer_run_files",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("rel_path", sa.String(length=700), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["customizer_runs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_customizer_run_files_run_id", "customizer_run_files", ["run_id"]
    )


def downgrade() -> None:
    op.drop_table("customizer_run_files")
    op.drop_table("customizer_runs")
