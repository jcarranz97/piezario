"""Catalogs and catalog members.

Revision ID: 0002_catalogs_and_members
Revises: 0001_initial_users_audit_log
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_catalogs_and_members"
down_revision: str | None = "0001_initial_users_audit_log"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

source_type = postgresql.ENUM(
    "github", "hosted", name="catalog_source_type", create_type=False
)
member_role = postgresql.ENUM("owner", "editor", name="member_role", create_type=False)


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    ]


def upgrade() -> None:
    source_type.create(op.get_bind(), checkfirst=True)
    member_role.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "catalogs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("source_type", source_type, nullable=False),
        sa.Column(
            "exclude",
            postgresql.ARRAY(sa.Text),
            nullable=False,
            server_default=sa.text(
                "ARRAY['node_modules','__pycache__','venv','build','dist']"
            ),
        ),
        sa.Column(
            "output_dirs",
            postgresql.ARRAY(sa.Text),
            nullable=False,
            server_default=sa.text("ARRAY['out','output']"),
        ),
        sa.Column("project_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("file_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("total_bytes", sa.BigInteger, nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index(
        "catalog_slug_active",
        "catalogs",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("active"),
    )

    op.create_table(
        "catalog_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "catalog_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("catalogs.id"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("role", member_role, nullable=False),
        sa.Column(
            "added_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id")
        ),
        *_timestamps(),
    )
    op.create_index(
        "catalog_member_unique_active",
        "catalog_members",
        ["catalog_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_index(
        "idx_catalog_members_user",
        "catalog_members",
        ["user_id"],
        postgresql_where=sa.text("active"),
    )

    op.create_foreign_key(
        "audit_log_catalog_id_fkey", "audit_log", "catalogs", ["catalog_id"], ["id"]
    )


def downgrade() -> None:
    op.drop_constraint("audit_log_catalog_id_fkey", "audit_log", type_="foreignkey")
    op.drop_table("catalog_members")
    op.drop_table("catalogs")
    member_role.drop(op.get_bind(), checkfirst=True)
    source_type.drop(op.get_bind(), checkfirst=True)
