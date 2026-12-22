"""Form values a member saved as a project's starting point.

Revision ID: 0015_customize_defaults
Revises: 0014_customizer_run_stage
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0015_customize_defaults"
down_revision: str | None = "0014_customizer_run_stage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("customize_defaults", JSONB, nullable=True))
    op.add_column(
        "projects",
        sa.Column(
            "customize_defaults_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "projects",
        sa.Column("customize_defaults_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("projects", "customize_defaults_at")
    op.drop_column("projects", "customize_defaults_by_user_id")
    op.drop_column("projects", "customize_defaults")
