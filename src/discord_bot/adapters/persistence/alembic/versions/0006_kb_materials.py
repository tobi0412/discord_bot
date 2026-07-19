"""Add KB materials table for versioned pedagogical content."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_kb_materials"
down_revision: str | Sequence[str] | None = "0005_crisis_cases"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.create_table(
        "kb_materials",
        sa.Column("material_id", sa.String(), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("content_text", sa.String(), nullable=False),
        sa.Column("source_label", sa.String(), nullable=True),
        sa.Column("created_by", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_version", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("material_id"),
    )
    op.create_index("ix_kb_materials_subject_id", "kb_materials", ["subject_id"])


def downgrade() -> None:
    """Revert revision."""
    op.drop_index("ix_kb_materials_subject_id", table_name="kb_materials")
    op.drop_table("kb_materials")
