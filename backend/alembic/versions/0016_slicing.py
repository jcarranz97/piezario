"""Slicer versions, slices and their files; profiles become an asset tree.

Revision ID: 0016_slicing
Revises: 0015_customize_defaults
Create Date: 2026-12-21 18:35:47.320616
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016_slicing"
down_revision: str | None = "0015_customize_defaults"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTION_CHANNEL = postgresql.ENUM(
    "web", "mcp", "sync", "system", name="action_channel", create_type=False
)
RUN_STATUS = postgresql.ENUM(
    "queued", "running", "done", "failed", name="run_status", create_type=False
)


def upgrade() -> None:
    # Slicer presets are imported like fonts and icons (FR-299).
    op.execute("ALTER TYPE asset_tree ADD VALUE IF NOT EXISTS 'profiles'")
    op.create_table(
        "slicer_versions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("family", sa.String(length=30), nullable=False),
        sa.Column("version", sa.String(length=60), nullable=False),
        sa.Column("release_url", sa.String(length=500), nullable=True),
        sa.Column("source_url", sa.String(length=1000), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("upstream_sha256", sa.String(length=64), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "installing",
                "testing",
                "installed",
                "active",
                "failed",
                "removed",
                name="slicer_status",
            ),
            nullable=False,
        ),
        sa.Column("stage", sa.String(length=40), nullable=True),
        sa.Column(
            "test_result", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("installed_by_user_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("installed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["installed_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "slicer_version_one_active",
        "slicer_versions",
        ["family"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "slicer_version_unique",
        "slicer_versions",
        ["family", "version"],
        unique=True,
        postgresql_where=sa.text("status <> 'removed' AND status <> 'failed'"),
    )
    op.create_table(
        "slice_jobs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("catalog_id", sa.UUID(), nullable=True),
        sa.Column("project_id", sa.UUID(), nullable=True),
        sa.Column("project_file_id", sa.UUID(), nullable=True),
        sa.Column("run_file_id", sa.UUID(), nullable=True),
        sa.Column("input_name", sa.String(length=300), nullable=False),
        sa.Column("requested_by_user_id", sa.UUID(), nullable=True),
        sa.Column("channel", ACTION_CHANNEL, nullable=False),
        sa.Column("family", sa.String(length=30), nullable=False),
        sa.Column("slicer_version_id", sa.UUID(), nullable=False),
        sa.Column("presets", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("plate", sa.Integer(), nullable=False),
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("is_test", sa.Boolean(), nullable=False),
        sa.Column("status", RUN_STATUS, nullable=False),
        sa.Column("stage", sa.String(length=20), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("log_tail", sa.Text(), nullable=True),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["catalog_id"],
            ["catalogs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["project_file_id"],
            ["project_files.id"],
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["run_file_id"],
            ["customizer_run_files.id"],
        ),
        sa.ForeignKeyConstraint(
            ["slicer_version_id"],
            ["slicer_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_slice_jobs_catalog_time",
        "slice_jobs",
        ["catalog_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "slice_job_cache_done",
        "slice_jobs",
        ["cache_key"],
        unique=True,
        postgresql_where=sa.text("status = 'done' AND expired_at IS NULL"),
    )
    op.create_table(
        "slice_job_files",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("job_id", sa.UUID(), nullable=False),
        sa.Column("rel_path", sa.String(length=700), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["slice_jobs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_slice_job_files_job_id"), "slice_job_files", ["job_id"], unique=False
    )


def downgrade() -> None:
    # The 'profiles' value stays in asset_tree: Postgres cannot drop one.
    op.drop_index(op.f("ix_slice_job_files_job_id"), table_name="slice_job_files")
    op.drop_table("slice_job_files")
    op.drop_index(
        "slice_job_cache_done",
        table_name="slice_jobs",
        postgresql_where=sa.text("status = 'done' AND expired_at IS NULL"),
    )
    op.drop_index("idx_slice_jobs_catalog_time", table_name="slice_jobs")
    op.drop_table("slice_jobs")
    op.drop_index(
        "slicer_version_unique",
        table_name="slicer_versions",
        postgresql_where=sa.text("status <> 'removed' AND status <> 'failed'"),
    )
    op.drop_index(
        "slicer_version_one_active",
        table_name="slicer_versions",
        postgresql_where=sa.text("status = 'active'"),
    )
    op.drop_table("slicer_versions")
    op.execute("DROP TYPE IF EXISTS slicer_status")
