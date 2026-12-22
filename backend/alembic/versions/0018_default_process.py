"""The process preset a catalog's Lab starts with.

Revision ID: 0018_default_process
Revises: 0017_preset_choices
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_default_process"
down_revision: str | None = "0017_preset_choices"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "catalog_preset_choices",
        sa.Column("default_process", sa.String(400), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("catalog_preset_choices", "default_process")
