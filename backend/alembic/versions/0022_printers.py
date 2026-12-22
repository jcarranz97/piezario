"""The catalog's printers and the scans that find them.

Revision ID: 0022_printers
Revises: 0021_slice_feedback
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0022_printers"
down_revision: str | None = "0021_slice_feedback"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "printers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "catalog_id", sa.Uuid(), sa.ForeignKey("catalogs.id"), nullable=False
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.Enum("moonraker", name="printer_kind"), nullable=False),
        sa.Column("address", sa.String(45), nullable=False),
        sa.Column("port", sa.Integer, nullable=False),
        sa.Column("credentials", sa.LargeBinary),
        sa.Column("model", sa.String(120)),
        sa.Column("serial", sa.String(120)),
        sa.Column("firmware", sa.String(60)),
        sa.Column("nozzles", postgresql.JSONB, nullable=False),
        sa.Column("status", postgresql.JSONB),
        sa.Column("status_at", sa.DateTime(timezone=True)),
        sa.Column("contact_error", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
    )
    op.create_index("idx_printers_catalog", "printers", ["catalog_id"])
    op.create_table(
        "printer_scans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "catalog_id", sa.Uuid(), sa.ForeignKey("catalogs.id"), nullable=False
        ),
        sa.Column(
            "requested_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "status",
            postgresql.ENUM(name="run_status", create_type=False),
            nullable=False,
        ),
        sa.Column("found", postgresql.JSONB, nullable=False),
        sa.Column("error", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("printer_scans")
    op.drop_table("printers")
    op.execute("DROP TYPE printer_kind")
