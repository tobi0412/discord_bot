"""Add DM disambiguation state and subject display names."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_dm_disambiguation"
down_revision: str | Sequence[str] | None = "0002_subject_registry"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.add_column(
        "subject_registry",
        sa.Column("display_name", sa.String(), nullable=False, server_default=""),
    )
    op.execute(
        "UPDATE subject_registry SET display_name = subject_id WHERE display_name = ''",
    )
    op.create_table(
        "dm_disambiguation_pending",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("original_message", sa.String(), nullable=False),
        sa.Column("candidate_subject_ids", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    """Revert revision."""
    op.drop_table("dm_disambiguation_pending")
    op.drop_column("subject_registry", "display_name")
