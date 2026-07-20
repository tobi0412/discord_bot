"""Fix domain timestamp columns that were created as varchar instead of timestamptz.

Some local Postgres DBs ended up with ``character varying`` for Alembic
``DateTime(timezone=True)`` columns. SqlAlchemy's ``UtcDateTime`` then crashed on
read (``str`` has no ``tzinfo``), which made A2 KB hydration fail closed after a
successful vector search.

SQLite unit-test DBs skip this revision (no ALTER COLUMN TYPE … USING).
Already-correct ``timestamptz`` columns are left unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_fix_datetime_column_types"
down_revision: str | Sequence[str] | None = "0013_drop_ltm_facts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, column, nullable)
_COLUMNS: tuple[tuple[str, str, bool], ...] = (
    ("config_store_field_history", "published_at", False),
    ("config_update_drafts", "created_at", False),
    ("config_update_drafts", "expires_at", False),
    ("crisis_cases", "opened_at", False),
    ("crisis_transcript_access_audits", "requested_at", False),
    ("dm_disambiguation_pending", "expires_at", False),
    ("feedback_entries", "created_at", False),
    ("follow_up_preferences", "last_contact_at", True),
    ("kb_materials", "created_at", False),
)


def upgrade() -> None:
    """Apply revision."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table, column, nullable in _COLUMNS:
        if not _is_character_varying(bind, table=table, column=column):
            continue
        if nullable:
            using = (
                f"CASE WHEN {column} IS NULL OR BTRIM({column}) = '' "
                f"THEN NULL ELSE {column}::timestamptz END"
            )
        else:
            using = f"{column}::timestamptz"
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN {column} TYPE TIMESTAMP WITH TIME ZONE USING {using}"
        )


def downgrade() -> None:
    """Revert revision."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table, column, _nullable in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE VARCHAR USING {column}::text")


def _is_character_varying(bind: sa.Connection, *, table: str, column: str) -> bool:
    data_type = bind.execute(
        sa.text(
            """
            SELECT data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = :table_name
              AND column_name = :column_name
            """
        ),
        {"table_name": table, "column_name": column},
    ).scalar_one_or_none()
    return data_type == "character varying"
