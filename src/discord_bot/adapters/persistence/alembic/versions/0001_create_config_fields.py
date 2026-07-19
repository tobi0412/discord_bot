"""Create config_store_fields and config_store_field_history tables."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_config_fields"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.create_table(
        "config_store_fields",
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("field_key", sa.String(), nullable=False),
        sa.Column("value_text", sa.Text(), nullable=False),
        sa.Column("source_version", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("subject_id", "field_key"),
    )
    op.create_table(
        "config_store_field_history",
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("field_key", sa.String(), nullable=False),
        sa.Column("source_version", sa.String(), nullable=False),
        sa.Column("value_text", sa.String(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("subject_id", "field_key", "source_version"),
    )


def downgrade() -> None:
    """Revert revision."""
    op.drop_table("config_store_field_history")
    op.drop_table("config_store_fields")
