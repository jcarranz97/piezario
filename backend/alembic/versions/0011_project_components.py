"""A kit's components, bound to projects (FR-095 to FR-101).

Revision ID: 0011_project_components
Revises: 0010_web_pricing
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_project_components"
down_revision: str | None = "0010_web_pricing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_components",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("parent_project_id", sa.UUID(), nullable=False),
        sa.Column("reference", sa.String(length=500), nullable=False),
        sa.Column("component_project_id", sa.UUID(), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column(
            "include_parts", postgresql.ARRAY(sa.String(length=20)), nullable=False
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "parent_project_id <> component_project_id", name="component_not_self"
        ),
        sa.CheckConstraint("quantity >= 1", name="component_quantity_positive"),
        sa.ForeignKeyConstraint(["component_project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["parent_project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_project_components_parent_project_id",
        "project_components",
        ["parent_project_id"],
    )
    op.create_index(
        "ix_project_components_component_project_id",
        "project_components",
        ["component_project_id"],
    )
    op.create_index(
        "project_component_unique_reference",
        "project_components",
        ["parent_project_id", "reference"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("project_components")
