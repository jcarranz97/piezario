"""Uploads carry the sha256 the client computed, checked on arrival.

Revision ID: 0006_upload_checksum
Revises: 0005_slice_summaries
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_upload_checksum"
down_revision: str | None = "0005_slice_summaries"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("uploads", sa.Column("sha256", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("uploads", "sha256")
