"""What members say about a slice, and each time it was printed.

Revision ID: 0021_slice_feedback
Revises: 0020_project_defaults
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_slice_feedback"
down_revision: str | None = "0020_project_defaults"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns(when: str) -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("slice_jobs.id"), nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(when, sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table("slice_prints", *_columns("printed_at"))
    op.create_index("ix_slice_prints_job_id", "slice_prints", ["job_id"])
    op.create_table(
        "slice_comments",
        *_columns("created_at"),
        sa.Column("body", sa.Text, nullable=False),
    )
    op.create_index("ix_slice_comments_job_id", "slice_comments", ["job_id"])


def downgrade() -> None:
    op.drop_table("slice_comments")
    op.drop_table("slice_prints")
