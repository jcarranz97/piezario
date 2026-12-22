"""The slicer presets each catalog shows in its Lab.

Revision ID: 0017_preset_choices
Revises: 0016_slicing
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0017_preset_choices"
down_revision: str | None = "0016_slicing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "catalog_preset_choices",
        sa.Column(
            "catalog_id", sa.Uuid(), sa.ForeignKey("catalogs.id"), primary_key=True
        ),
        sa.Column("family", sa.String(30), primary_key=True),
        sa.Column("machines", JSONB, nullable=False),
        sa.Column("processes", JSONB, nullable=False),
        sa.Column("filaments", JSONB, nullable=False),
        sa.Column(
            "updated_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("catalog_preset_choices")
