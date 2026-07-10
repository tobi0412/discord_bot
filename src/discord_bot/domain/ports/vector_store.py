"""VectorStore port for semantic KB retrieval."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import (
    SubjectId,
    VectorIndexEntry,
    VectorSearchResult,
    VectorUpsertResult,
)


class VectorStore(Protocol):
    """Index-only semantic retrieval store partitioned by subject_id."""

    async def upsert_chunks(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
    ) -> VectorUpsertResult:
        """Upsert embedding entries for chunks that belong to the subject."""

    async def search(
        self,
        *,
        subject_id: SubjectId,
        embedding: tuple[float, ...],
        limit: int,
    ) -> VectorSearchResult:
        """Return ranked chunk references for one subject."""
