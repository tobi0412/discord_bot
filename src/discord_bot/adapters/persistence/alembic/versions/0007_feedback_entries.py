"""Add anonymized feedback entries table."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_feedback_entries"
down_revision: str | Sequence[str] | None = "0006_kb_materials"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.create_table(
        "feedback_entries",
        sa.Column("entry_id", sa.String(), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("axis", sa.String(), nullable=False),
        sa.Column("body", sa.String(), nullable=False),
        sa.Column("hostile", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("entry_id"),
    )
    op.create_index("ix_feedback_entries_subject_id", "feedback_entries", ["subject_id"])


def downgrade() -> None:
    """Revert revision."""
    op.drop_index("ix_feedback_entries_subject_id", table_name="feedback_entries")
    op.drop_table("feedback_entries")
