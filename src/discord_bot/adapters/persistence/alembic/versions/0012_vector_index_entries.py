"""Add pgvector-backed vector index entries (PostgreSQL only).

The vector index is the non-canonical embedding layer behind the VectorStore
port (ADR-0003). It exists only on PostgreSQL with the pgvector extension;
other dialects (e.g. throwaway SQLite in unit tests) skip this revision
because no adapter reads a vector index there. The embedding column is
dimensionless ``vector`` so the embedding model can change without a schema
migration; v1 searches with exact scans, so no ANN index is created.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0012_vector_index_entries"
down_revision: str | Sequence[str] | None = "0011_crisis_case_closure"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply revision."""
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        """
        CREATE TABLE vector_index_entries (
            chunk_id TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            material_id TEXT NOT NULL,
            source_version TEXT NOT NULL,
            embedding vector NOT NULL,
            PRIMARY KEY (chunk_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_vector_index_entries_subject_id ON vector_index_entries (subject_id)"
    )


def downgrade() -> None:
    """Revert revision."""
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP TABLE IF EXISTS vector_index_entries")
