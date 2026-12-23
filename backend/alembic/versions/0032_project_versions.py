"""Versions of the projects the server owns, and bytes sent for a push.

Revision ID: 0032_project_versions
Revises: 0031_bambu_printers
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0032_project_versions"
down_revision: str | None = "0031_bambu_printers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)


def _existing(name: str) -> postgresql.ENUM:
    return postgresql.ENUM(name=name, create_type=False)


def upgrade() -> None:
    op.execute("ALTER TYPE action_channel ADD VALUE IF NOT EXISTS 'cli'")
    op.add_column("projects", sa.Column("version", sa.Integer))
    op.alter_column("uploads", "project_id", existing_type=UUID, nullable=True)
    op.create_table(
        "project_versions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("path", sa.String(500), nullable=False),
        sa.Column("event", sa.String(20), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column(
            "author_user_id", UUID, sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("channel", _existing("action_channel"), nullable=False),
        sa.Column("restored_from", sa.Integer),
        sa.Column("kept", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("purged_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "number", name="project_version_number"),
        sa.CheckConstraint("number >= 1", name="project_version_from_one"),
    )
    op.create_table(
        "project_version_files",
        sa.Column(
            "version_id", UUID, sa.ForeignKey("project_versions.id"), primary_key=True
        ),
        sa.Column("rel_path", sa.String(700), primary_key=True),
        sa.Column("kind", _existing("file_kind"), nullable=False),
        sa.Column("is_output", sa.Boolean, nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("renamed_from", sa.String(700)),
        sa.Column("purged", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "idx_version_files_key",
        "project_version_files",
        ["storage_key"],
        postgresql_where=sa.text("NOT purged"),
    )
    # Version 1 of every project the server owns is what it holds today;
    # what was replaced before was never written down.
    op.execute(
        """
        INSERT INTO project_versions
            (id, project_id, number, path, event, message, channel, created_at)
        SELECT gen_random_uuid(), p.id, 1, p.path, 'first', '', 'system',
               p.content_updated_at
        FROM projects p JOIN catalogs c ON c.id = p.catalog_id
        WHERE c.source_type = 'hosted' OR p.server_only
        """
    )
    op.execute(
        """
        INSERT INTO project_version_files
            (version_id, rel_path, kind, is_output, size_bytes, content_hash,
             storage_key)
        SELECT v.id, f.rel_path, f.kind, f.is_output, f.size_bytes, f.content_hash,
               f.storage_key
        FROM project_versions v JOIN project_files f ON f.project_id = v.project_id
        WHERE f.active AND f.origin <> 'generated'
        """
    )
    op.execute(
        "UPDATE projects p SET version = 1 FROM project_versions v "
        "WHERE v.project_id = p.id"
    )


def downgrade() -> None:
    op.drop_table("project_version_files")
    op.drop_table("project_versions")
    op.execute("DELETE FROM uploads WHERE project_id IS NULL")
    op.alter_column("uploads", "project_id", existing_type=UUID, nullable=False)
    op.drop_column("projects", "version")
    # The channel stays: an enum value cannot be dropped, and the audit log
    # keeps what it says.
