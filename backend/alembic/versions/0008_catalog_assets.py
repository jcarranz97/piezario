"""Fonts and icons: the catalog's asset trees, from a sync or the server.

Revision ID: 0008_catalog_assets
Revises: 0007_server_only_projects
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_catalog_assets"
down_revision: str | None = "0007_server_only_projects"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    tree = postgresql.ENUM("fonts", "icons", name="asset_tree")
    tree.create(op.get_bind())
    op.create_table(
        "catalog_assets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("catalog_id", sa.UUID(), nullable=False),
        sa.Column(
            "tree",
            postgresql.ENUM("fonts", "icons", name="asset_tree", create_type=False),
            nullable=False,
        ),
        sa.Column("rel_path", sa.String(length=700), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.Column(
            "origin",
            postgresql.ENUM(
                "upload", "github", "generated", name="file_origin", create_type=False
            ),
            nullable=False,
        ),
        sa.Column(
            "meta",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("uploaded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("size_bytes >= 0", name="catalog_asset_size_non_negative"),
        sa.ForeignKeyConstraint(["catalog_id"], ["catalogs.id"]),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "catalog_asset_path_active",
        "catalog_assets",
        ["catalog_id", "tree", "rel_path"],
        unique=True,
        postgresql_where=sa.text("active"),
    )


def downgrade() -> None:
    op.drop_index("catalog_asset_path_active", table_name="catalog_assets")
    op.drop_table("catalog_assets")
    postgresql.ENUM(name="asset_tree").drop(op.get_bind())
