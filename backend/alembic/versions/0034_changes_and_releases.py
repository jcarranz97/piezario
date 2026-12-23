"""Every version becomes a change, and releases say which one is used.

Revision ID: 0034_changes_and_releases
Revises: 0033_api_tokens
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0034_changes_and_releases"
down_revision: str | None = "0033_api_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
RENAMED = (
    ("project_versions", "project_changes"),
    ("project_version_files", "project_change_files"),
)
NAMES = (
    # (table, old, new)
    ("project_changes", "project_version_number", "project_change_number"),
    ("project_changes", "project_version_from_one", "project_change_from_one"),
)


def upgrade() -> None:
    for old, new in RENAMED:
        op.rename_table(old, new)
    for table, old, new in NAMES:
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {old} TO {new}")
    op.alter_column("project_change_files", "version_id", new_column_name="change_id")
    op.execute("ALTER INDEX idx_version_files_key RENAME TO idx_change_files_key")
    op.create_table(
        "project_releases",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("project_id", UUID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("change", sa.Integer, nullable=False),
        sa.Column("notes", sa.Text, nullable=False),
        sa.Column(
            "author_user_id", UUID, sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column(
            "channel",
            postgresql.ENUM(name="action_channel", create_type=False),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "number", name="project_release_number"),
    )
    op.alter_column("projects", "version", new_column_name="head")
    op.add_column("projects", sa.Column("released_change", sa.Integer))
    op.add_column("projects", sa.Column("release", sa.Integer))
    op.add_column("projects", sa.Column("copy_of", UUID, sa.ForeignKey("projects.id")))
    op.add_column("projects", sa.Column("copy_change", sa.Integer))
    op.add_column("projects", sa.Column("copy_used_at", sa.DateTime(timezone=True)))
    op.drop_index("project_catalog_path_active", table_name="projects")
    op.create_index(
        "project_catalog_path_active",
        "projects",
        ["catalog_id", "path"],
        unique=True,
        postgresql_where=sa.text("active AND copy_of IS NULL"),
    )
    op.create_index(
        "project_copy_of_change", "projects", ["copy_of", "copy_change"], unique=True
    )
    # What everybody has today is release 1.
    op.execute("UPDATE projects SET released_change = head, release = 1 WHERE head > 0")
    op.execute(
        """
        INSERT INTO project_releases
            (id, project_id, number, change, notes, author_user_id, channel, created_at)
        SELECT gen_random_uuid(), p.id, 1, c.number, '', c.author_user_id, c.channel,
               c.created_at
        FROM projects p JOIN project_changes c
          ON c.project_id = p.id AND c.number = p.head
        """
    )


def downgrade() -> None:
    # Working copies are made again when asked for; what hangs from one goes
    # to the project it is of.
    for table in ("slice_jobs", "customizer_runs", "print_jobs", "uploads"):
        op.execute(
            f"UPDATE {table} t SET project_id = p.copy_of FROM projects p "  # noqa: S608
            "WHERE p.id = t.project_id AND p.copy_of IS NOT NULL"
        )
    copies = "SELECT id FROM projects WHERE copy_of IS NOT NULL"
    files = f"SELECT id FROM project_files WHERE project_id IN ({copies})"  # noqa: S608
    op.execute(
        "UPDATE slice_jobs SET project_file_id = NULL "  # noqa: S608
        f"WHERE project_file_id IN ({files})"
    )
    op.execute(
        "UPDATE projects SET cover_file_id = NULL "  # noqa: S608
        f"WHERE cover_file_id IN ({files})"
    )
    op.execute(f"DELETE FROM slice_summaries WHERE project_file_id IN ({files})")  # noqa: S608
    op.execute(f"DELETE FROM project_components WHERE parent_project_id IN ({copies})")  # noqa: S608
    op.execute(f"DELETE FROM project_files WHERE project_id IN ({copies})")  # noqa: S608
    op.execute("DELETE FROM projects WHERE copy_of IS NOT NULL")
    op.drop_index("project_copy_of_change", table_name="projects")
    op.drop_index("project_catalog_path_active", table_name="projects")
    op.create_index(
        "project_catalog_path_active",
        "projects",
        ["catalog_id", "path"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    for column in (
        "copy_used_at",
        "copy_change",
        "copy_of",
        "release",
        "released_change",
    ):
        op.drop_column("projects", column)
    op.alter_column("projects", "head", new_column_name="version")
    op.drop_table("project_releases")
    op.execute("ALTER INDEX idx_change_files_key RENAME TO idx_version_files_key")
    op.alter_column("project_change_files", "change_id", new_column_name="version_id")
    for table, old, new in NAMES:
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {new} TO {old}")
    for old, new in reversed(RENAMED):
        op.rename_table(new, old)
