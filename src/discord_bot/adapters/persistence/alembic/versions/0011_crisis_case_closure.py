"""Add crisis case closure audit metadata."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_crisis_case_closure"
down_revision: str | Sequence[str] | None = "0010_ltm_facts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.add_column(
        "crisis_cases",
        sa.Column("closed_by_user_id", sa.String(), nullable=True),
    )
    op.add_column(
        "crisis_cases",
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "crisis_cases",
        sa.Column("safety_hold_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_crisis_cases_user_subject_hold",
        "crisis_cases",
        ["user_id", "subject_id", "safety_hold_until"],
    )


def downgrade() -> None:
    """Revert revision."""
    op.drop_index("ix_crisis_cases_user_subject_hold", table_name="crisis_cases")
    op.drop_column("crisis_cases", "safety_hold_until")
    op.drop_column("crisis_cases", "closed_at")
    op.drop_column("crisis_cases", "closed_by_user_id")
