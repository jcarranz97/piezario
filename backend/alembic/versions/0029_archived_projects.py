"""Projects put away: hidden from the grid, and still there.

Revision ID: 0029_archived_projects
Revises: 0028_print_pictures
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029_archived_projects"
down_revision: str | None = "0028_print_pictures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("archived_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("projects", "archived_at")
