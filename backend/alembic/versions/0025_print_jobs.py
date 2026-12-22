"""Each printer's queue and history, and whether its bed is clear.

Revision ID: 0025_print_jobs
Revises: 0024_project_listings
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0025_print_jobs"
down_revision: str | None = "0024_project_listings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = (
    "queued",
    "uploading",
    "printing",
    "paused",
    "finished",
    "failed",
    "cancelled",
)


def upgrade() -> None:
    op.add_column(
        "printers",
        sa.Column("bed_clear", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.alter_column("printers", "bed_clear", server_default=None)
    op.create_table(
        "print_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "printer_id", sa.Uuid(), sa.ForeignKey("printers.id"), nullable=False
        ),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id")),
        sa.Column(
            "slice_job_id",
            sa.Uuid(),
            sa.ForeignKey("slice_jobs.id", ondelete="SET NULL"),
        ),
        sa.Column("plate", sa.Integer, nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("slots", JSONB, nullable=False),
        sa.Column("options", JSONB, nullable=False),
        sa.Column("estimated_seconds", sa.Integer),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("status", sa.Enum(*STATUSES, name="print_status"), nullable=False),
        sa.Column("command", sa.String(10)),
        sa.Column("error", sa.Text),
        sa.Column(
            "requested_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("reported_seconds", sa.Integer),
    )
    op.create_index("idx_print_jobs_printer", "print_jobs", ["printer_id", "status"])
    # One at a time, whatever goes wrong above the database.
    op.create_index(
        "print_job_one_running",
        "print_jobs",
        ["printer_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('uploading', 'printing', 'paused')"),
    )


def downgrade() -> None:
    op.drop_table("print_jobs")
    op.execute("DROP TYPE print_status")
    op.drop_column("printers", "bed_clear")
