"""Process settings a project's files are sliced with, over the preset's.

Revision ID: 0027_project_process_changes
Revises: 0026_printer_frames
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0027_project_process_changes"
down_revision: str | None = "0026_printer_frames"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "project_preset_defaults",
        sa.Column(
            "changes", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
    )


def downgrade() -> None:
    op.drop_column("project_preset_defaults", "changes")
