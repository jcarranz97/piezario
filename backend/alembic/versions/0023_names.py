"""A name of one's own for a slice and for a customizer run.

Revision ID: 0023_names
Revises: 0022_printers
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023_names"
down_revision: str | None = "0022_printers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("slice_jobs", sa.Column("name", sa.String(120)))
    op.add_column("customizer_runs", sa.Column("name", sa.String(120)))


def downgrade() -> None:
    op.drop_column("customizer_runs", "name")
    op.drop_column("slice_jobs", "name")
