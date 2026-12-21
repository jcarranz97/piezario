"""Projects, files, catalog sources, syncs and the job queue.

Revision ID: 0003_projects_sources_jobs
Revises: 0002_catalogs_and_members
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_projects_sources_jobs"
down_revision: str | None = "0002_catalogs_and_members"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RUN_STATUS = postgresql.ENUM(
    "queued", "running", "done", "failed", name="run_status", create_type=False
)
SYNC_STATUS = postgresql.ENUM(
    "never_run", "running", "ok", "failed", name="sync_status", create_type=False
)
FILE_KIND = postgresql.ENUM(
    "print",
    "mesh",
    "cad",
    "script",
    "electronics",
    "firmware",
    "image",
    "doc",
    "other",
    name="file_kind",
    create_type=False,
)
FILE_ORIGIN = postgresql.ENUM(
    "upload", "github", "generated", name="file_origin", create_type=False
)
SYNC_CHANGE_KIND = postgresql.ENUM(
    "created",
    "updated",
    "moved",
    "suspected_move",
    "removed",
    name="sync_change_kind",
    create_type=False,
)
ENUMS = [RUN_STATUS, SYNC_STATUS, FILE_KIND, FILE_ORIGIN, SYNC_CHANGE_KIND]


def upgrade() -> None:
    for enum in ENUMS:
        enum.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "jobs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=60), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", RUN_STATUS, nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("run_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_jobs_queued",
        "jobs",
        ["run_after"],
        unique=False,
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_table(
        "catalog_sources",
        sa.Column("catalog_id", sa.UUID(), nullable=False),
        sa.Column("repo_url", sa.String(length=500), nullable=False),
        sa.Column("repo_full_name", sa.String(length=300), nullable=False),
        sa.Column("branch", sa.String(length=200), nullable=False),
        sa.Column("subdirectory", sa.String(length=500), nullable=True),
        sa.Column("token_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("token_expires_at", sa.Date(), nullable=True),
        sa.Column("sync_interval_minutes", sa.Integer(), nullable=True),
        sa.Column("last_commit_sha", sa.String(length=64), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", SYNC_STATUS, nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["catalog_id"],
            ["catalogs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "catalog_source_one_active",
        "catalog_sources",
        ["catalog_id"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "projects",
        sa.Column("catalog_id", sa.UUID(), nullable=False),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("has_readme", sa.Boolean(), nullable=False),
        sa.Column("tags", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("capabilities", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=60), nullable=True),
        sa.Column("declared_date", sa.Date(), nullable=True),
        sa.Column("materials", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("printers", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("profiles", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("source_url", sa.String(length=500), nullable=True),
        sa.Column("license", sa.String(length=120), nullable=True),
        sa.Column("cover_file_id", sa.UUID(), nullable=True),
        sa.Column("failure_risk", sa.String(length=10), nullable=True),
        sa.Column("labor_minutes", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("labor_basis", sa.String(length=10), nullable=False),
        sa.Column("shipping_cost", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("markup_percent", sa.Numeric(precision=9, scale=4), nullable=True),
        sa.Column("discount_percent", sa.Numeric(precision=9, scale=4), nullable=True),
        sa.Column("yield_units", sa.Integer(), nullable=False),
        sa.Column("preferred_filament_key", sa.String(length=120), nullable=True),
        sa.Column("customize", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "extra_frontmatter", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("tree_hash", sa.String(length=64), nullable=True),
        sa.Column("import_warnings", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("content_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "(markup_percent IS NULL OR markup_percent >= 0) AND "
            "(discount_percent IS NULL OR discount_percent >= 0)",
            name="project_percentages_non_negative",
        ),
        sa.CheckConstraint("yield_units >= 1", name="project_yield_positive"),
        sa.ForeignKeyConstraint(
            ["catalog_id"],
            ["catalogs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_projects_capabilities",
        "projects",
        ["capabilities"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "idx_projects_catalog",
        "projects",
        ["catalog_id"],
        unique=False,
        postgresql_where=sa.text("active"),
    )
    op.create_index(
        "idx_projects_tags", "projects", ["tags"], unique=False, postgresql_using="gin"
    )
    op.create_index(
        "project_catalog_path_active",
        "projects",
        ["catalog_id", "path"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "sync_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("catalog_id", sa.UUID(), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("requested_by_user_id", sa.UUID(), nullable=True),
        sa.Column("commit_sha", sa.String(length=64), nullable=True),
        sa.Column("status", SYNC_STATUS, nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("error_code", sa.String(length=60), nullable=True),
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("stats", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["catalog_id"],
            ["catalogs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_sync_runs_catalog_time",
        "sync_runs",
        ["catalog_id", "started_at"],
        unique=False,
    )
    op.create_table(
        "project_files",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("rel_path", sa.String(length=700), nullable=False),
        sa.Column("kind", FILE_KIND, nullable=False),
        sa.Column("is_output", sa.Boolean(), nullable=False),
        sa.Column("is_derived", sa.Boolean(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.Column("origin", FILE_ORIGIN, nullable=False),
        sa.Column("uploaded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("size_bytes >= 0", name="project_file_size_non_negative"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_foreign_key(
        "projects_cover_file_fk", "projects", "project_files", ["cover_file_id"], ["id"]
    )
    op.create_index(
        "idx_project_files_hash", "project_files", ["content_hash"], unique=False
    )
    op.create_index(
        "idx_project_files_project",
        "project_files",
        ["project_id"],
        unique=False,
        postgresql_where=sa.text("active"),
    )
    op.create_index(
        "project_file_path_active",
        "project_files",
        ["project_id", "rel_path"],
        unique=True,
        postgresql_where=sa.text("active AND origin <> 'generated'"),
    )
    op.create_table(
        "project_path_history",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("catalog_id", sa.UUID(), nullable=False),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["catalog_id"],
            ["catalogs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_project_path_history_lookup",
        "project_path_history",
        ["catalog_id", "path"],
        unique=False,
    )
    op.create_table(
        "sync_changes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("sync_run_id", sa.UUID(), nullable=False),
        sa.Column("catalog_id", sa.UUID(), nullable=False),
        sa.Column("kind", SYNC_CHANGE_KIND, nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=True),
        sa.Column("previous_path", sa.String(length=500), nullable=True),
        sa.Column("new_path", sa.String(length=500), nullable=True),
        sa.Column("candidate_project_id", sa.UUID(), nullable=True),
        sa.Column("match_confidence", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_user_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["candidate_project_id"],
            ["projects.id"],
        ),
        sa.ForeignKeyConstraint(
            ["catalog_id"],
            ["catalogs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_user_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["sync_run_id"],
            ["sync_runs.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_sync_changes_run", "sync_changes", ["sync_run_id"], unique=False
    )
    op.create_index(
        "idx_sync_changes_unresolved",
        "sync_changes",
        ["catalog_id"],
        unique=False,
        postgresql_where=sa.text("resolved_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "idx_sync_changes_unresolved",
        table_name="sync_changes",
        postgresql_where=sa.text("resolved_at IS NULL"),
    )
    op.drop_index("idx_sync_changes_run", table_name="sync_changes")
    op.drop_table("sync_changes")
    op.drop_index("idx_project_path_history_lookup", table_name="project_path_history")
    op.drop_table("project_path_history")
    op.drop_constraint("projects_cover_file_fk", "projects", type_="foreignkey")
    op.drop_index(
        "project_file_path_active",
        table_name="project_files",
        postgresql_where=sa.text("active AND origin <> 'generated'"),
    )
    op.drop_index(
        "idx_project_files_project",
        table_name="project_files",
        postgresql_where=sa.text("active"),
    )
    op.drop_index("idx_project_files_hash", table_name="project_files")
    op.drop_table("project_files")
    op.drop_index("idx_sync_runs_catalog_time", table_name="sync_runs")
    op.drop_table("sync_runs")
    op.drop_index(
        "project_catalog_path_active",
        table_name="projects",
        postgresql_where=sa.text("active"),
    )
    op.drop_index("idx_projects_tags", table_name="projects", postgresql_using="gin")
    op.drop_index(
        "idx_projects_catalog",
        table_name="projects",
        postgresql_where=sa.text("active"),
    )
    op.drop_index(
        "idx_projects_capabilities", table_name="projects", postgresql_using="gin"
    )
    op.drop_table("projects")
    op.drop_index(
        "catalog_source_one_active",
        table_name="catalog_sources",
        postgresql_where=sa.text("active"),
    )
    op.drop_table("catalog_sources")
    op.drop_index(
        "idx_jobs_queued",
        table_name="jobs",
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.drop_table("jobs")
    for enum in reversed(ENUMS):
        enum.drop(op.get_bind(), checkfirst=True)
