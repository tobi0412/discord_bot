"""Add crisis cases and crisis transcript access audits."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_crisis_cases"
down_revision: str | Sequence[str] | None = "0003_dm_disambiguation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.create_table(
        "crisis_cases",
        sa.Column("case_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("crisis_level", sa.String(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("thread_ref", sa.String(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.PrimaryKeyConstraint("case_id"),
    )
    op.create_index(
        "ix_crisis_cases_user_subject_active",
        "crisis_cases",
        ["user_id", "subject_id", "active"],
    )
    op.create_table(
        "crisis_transcript_access_audits",
        sa.Column("audit_id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("case_id", sa.String(), nullable=False),
        sa.Column("requester_user_id", sa.String(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("message_count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("audit_id"),
    )


def downgrade() -> None:
    """Revert revision."""
    op.drop_table("crisis_transcript_access_audits")
    op.drop_index("ix_crisis_cases_user_subject_active", table_name="crisis_cases")
    op.drop_table("crisis_cases")
