"""Add LTM facts for cross-session continuity and follow-up."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_ltm_facts"
down_revision: str | Sequence[str] | None = "0009_digest_deliveries"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.create_table(
        "ltm_facts",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("session_closed_at", sa.String(), nullable=False),
        sa.Column("topic", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "subject_id", "session_closed_at"),
    )
    op.create_index("ix_ltm_facts_subject_id", "ltm_facts", ["subject_id"])


def downgrade() -> None:
    """Revert revision."""
    op.drop_index("ix_ltm_facts_subject_id", table_name="ltm_facts")
    op.drop_table("ltm_facts")
