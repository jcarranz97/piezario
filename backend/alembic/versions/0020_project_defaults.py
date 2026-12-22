"""The slicer presets a project's files start with in the Lab.

Revision ID: 0020_project_defaults
Revises: 0019_default_filament
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0020_project_defaults"
down_revision: str | None = "0019_default_filament"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_preset_defaults",
        sa.Column(
            "project_id", sa.Uuid(), sa.ForeignKey("projects.id"), primary_key=True
        ),
        sa.Column("family", sa.String(30), primary_key=True),
        sa.Column("process", sa.String(400), nullable=True),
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
    op.drop_table("project_preset_defaults")
