"""Add config update drafts and Config Store field version history."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_config_update_drafts"
down_revision: str | Sequence[str] | None = "0003_dm_disambiguation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.create_table(
        "config_store_field_history",
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("field_key", sa.String(), nullable=False),
        sa.Column("source_version", sa.String(), nullable=False),
        sa.Column("value_text", sa.String(), nullable=False),
        sa.Column("published_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("subject_id", "field_key", "source_version"),
    )
    op.create_table(
        "config_update_drafts",
        sa.Column("draft_id", sa.String(), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("expires_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("draft_id"),
    )
    op.create_table(
        "config_update_draft_fields",
        sa.Column("draft_id", sa.String(), nullable=False),
        sa.Column("field_key", sa.String(), nullable=False),
        sa.Column("proposed_value_text", sa.String(), nullable=False),
        sa.Column("source_fragment", sa.String(), nullable=False),
        sa.Column("observed_source_version", sa.String(), nullable=True),
        sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.PrimaryKeyConstraint("draft_id", "field_key"),
    )


def downgrade() -> None:
    """Revert revision."""
    op.drop_table("config_update_draft_fields")
    op.drop_table("config_update_drafts")
    op.drop_table("config_store_field_history")
