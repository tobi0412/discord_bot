"""Add digest delivery log for weekly digest dedup."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_digest_deliveries"
down_revision: str | Sequence[str] | None = "0008_follow_up_preferences"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.create_table(
        "digest_deliveries",
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("sent_on", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("subject_id", "sent_on"),
    )


def downgrade() -> None:
    """Revert revision."""
    op.drop_table("digest_deliveries")
