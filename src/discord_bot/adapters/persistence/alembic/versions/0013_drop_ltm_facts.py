"""Drop the ltm_facts table — LTM moved onto the LangGraph PostgresStore (#128).

ADR-0004 §1 + §6 step 5: long-term memory now lives on the LangGraph Store
(namespace ``("ltm", subject_id, user_id)``), so the SQLAlchemy ``ltm_facts`` table
and its ``SqlAlchemyLtmStore`` retire. No production data exists (all DBs are local
and disposable), so this is a straight drop; ``downgrade`` recreates the old shape.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_drop_ltm_facts"
down_revision: str | Sequence[str] | None = "0012_vector_index_entries"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    op.drop_index("ix_ltm_facts_subject_id", table_name="ltm_facts")
    op.drop_table("ltm_facts")


def downgrade() -> None:
    """Revert revision."""
    op.create_table(
        "ltm_facts",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("subject_id", sa.String(), nullable=False),
        sa.Column("session_closed_at", sa.String(), nullable=False),
        sa.Column("topic", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "subject_id", "session_closed_at"),
    )
    op.create_index("ix_ltm_facts_subject_id", "ltm_facts", ["subject_id"])
