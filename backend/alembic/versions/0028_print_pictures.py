"""A small picture of each print, to know it at a glance.

Revision ID: 0028_print_pictures
Revises: 0027_project_process_changes
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_print_pictures"
down_revision: str | None = "0027_project_process_changes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("print_jobs", sa.Column("picture", sa.LargeBinary))
    op.add_column("printers", sa.Column("picture", sa.LargeBinary))
    op.add_column("printers", sa.Column("picture_of", sa.Text))


def downgrade() -> None:
    op.drop_column("printers", "picture_of")
    op.drop_column("printers", "picture")
    op.drop_column("print_jobs", "picture")
