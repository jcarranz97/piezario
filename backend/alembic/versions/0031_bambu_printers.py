"""Bambu Lab printers, and the certificate each is known by.

Revision ID: 0031_bambu_printers
Revises: 0030_import_parts
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_bambu_printers"
down_revision: str | None = "0030_import_parts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE printer_kind ADD VALUE IF NOT EXISTS 'bambu'")
    op.add_column("printers", sa.Column("certificate", sa.Text))


def downgrade() -> None:
    # An enum value cannot be dropped; the printers using it are put away.
    op.execute(
        "UPDATE printers SET active = false, credentials = NULL, "
        "kind = 'moonraker' WHERE kind = 'bambu'"
    )
    op.drop_column("printers", "certificate")
