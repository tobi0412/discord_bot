"""Add opt-in follow-up preferences table."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_follow_up_preferences"
down_revision: str | Sequence[str] | None = "0007_feedback_entries"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.create_table(
        "follow_up_preferences",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("follow_up_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("dm_contactable", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_contact_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("user_id", "subject_id"),
    )


def downgrade() -> None:
    """Revert revision."""
    op.drop_table("follow_up_preferences")
