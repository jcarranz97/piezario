"""A customizable project's form, read in the sandbox (FR-272, FR-280).

Revision ID: 0012_customize_schema
Revises: 0011_project_components
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_customize_schema"
down_revision: str | None = "0011_project_components"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "customize_schema", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
    )
    op.add_column("projects", sa.Column("customize_error", sa.Text(), nullable=True))
    op.add_column(
        "projects", sa.Column("customize_rev", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "projects",
        sa.Column("customize_checked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "projects",
        sa.Column(
            "customize_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    for name in (
        "customize_enabled",
        "customize_checked_at",
        "customize_rev",
        "customize_error",
        "customize_schema",
    ):
        op.drop_column("projects", name)
