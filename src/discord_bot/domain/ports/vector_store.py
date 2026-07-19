"""VectorStore port for semantic KB retrieval."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.kb import (
    VectorIndexEntry,
    VectorSearchResult,
    VectorUpsertResult,
)
from discord_bot.domain.models import SubjectId


class VectorStore(Protocol):
    """Index-only semantic retrieval store partitioned by subject_id."""

    async def upsert_chunks(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
    ) -> VectorUpsertResult:
        """Upsert embedding entries for chunks that belong to the subject.

        Entries whose ``subject_id`` differs from the partition argument are
        ignored and excluded from the reported chunk count; implementations
        must never write them into another subject's partition.
        """

    async def search(
        self,
        *,
        subject_id: SubjectId,
        embedding: tuple[float, ...],
        limit: int,
    ) -> VectorSearchResult:
        """Return ranked chunk references for one subject."""

    async def replace_subject_index(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
    ) -> VectorUpsertResult:
        """Atomically replace every entry for one subject (index rebuild)."""
