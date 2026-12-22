"""What of a repository is copied into a hosted catalog.

Revision ID: 0030_import_parts
Revises: 0029_archived_projects
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0030_import_parts"
down_revision: str | None = "0029_archived_projects"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("catalog_sources", sa.Column("parts", postgresql.ARRAY(sa.Text)))


def downgrade() -> None:
    op.drop_column("catalog_sources", "parts")
