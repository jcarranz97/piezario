"""The filament preset a catalog's Lab starts with.

Revision ID: 0019_default_filament
Revises: 0018_default_process
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_default_filament"
down_revision: str | None = "0018_default_process"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "catalog_preset_choices",
        sa.Column("default_filament", sa.String(400), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("catalog_preset_choices", "default_filament")
