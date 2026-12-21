"""Server-only projects in GitHub-backed catalogs, and their adoption.

Revision ID: 0007_server_only_projects
Revises: 0006_upload_checksum
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_server_only_projects"
down_revision: str | None = "0006_upload_checksum"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "server_only", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    # ADD VALUE cannot run inside a transaction block on older servers;
    # PostgreSQL 12+ allows it as long as the value is not used in it.
    op.execute("ALTER TYPE sync_change_kind ADD VALUE IF NOT EXISTS 'adopted'")


def downgrade() -> None:
    # An enum value cannot be dropped; rows using it become 'created'.
    op.execute("UPDATE sync_changes SET kind = 'created' WHERE kind = 'adopted'")
    op.drop_column("projects", "server_only")
