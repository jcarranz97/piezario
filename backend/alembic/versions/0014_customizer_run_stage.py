"""Where a running generation is, for the page to show.

Revision ID: 0014_customizer_run_stage
Revises: 0013_customizer_runs
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_customizer_run_stage"
down_revision: str | None = "0013_customizer_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "customizer_runs", sa.Column("stage", sa.String(length=20), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("customizer_runs", "stage")
