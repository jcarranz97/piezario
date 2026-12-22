"""The last picture from each printer's camera, while somebody watches.

Revision ID: 0026_printer_frames
Revises: 0025_print_jobs
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_printer_frames"
down_revision: str | None = "0025_print_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Unlogged: rewritten every second and worth nothing after a crash.
    op.create_table(
        "printer_frames",
        sa.Column(
            "printer_id",
            sa.Uuid(),
            sa.ForeignKey("printers.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("wanted_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("image", sa.LargeBinary),
        sa.Column("taken_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.Text),
        prefixes=["UNLOGGED"],
    )


def downgrade() -> None:
    op.drop_table("printer_frames")
