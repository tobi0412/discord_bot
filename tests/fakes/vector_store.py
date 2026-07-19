"""In-memory VectorStore fake for tests."""

from __future__ import annotations

from discord_bot.domain.kb import (
    VectorIndexEntry,
    VectorSearchCompleted,
    VectorSearchHit,
    VectorSearchResult,
    VectorStoreUnavailable,
    VectorUpserted,
    VectorUpsertResult,
)
from discord_bot.domain.models import (
    KbChunkId,
    SubjectId,
)


class FakeVectorStore:
    """Subject-partitioned vector index with deterministic score ordering."""

    def __init__(self, *, unavailable: bool = False) -> None:
        self._unavailable = unavailable
        self._entries: dict[tuple[SubjectId, KbChunkId], VectorIndexEntry] = {}

    async def upsert_chunks(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
    ) -> VectorUpsertResult:
        if self._unavailable:
            return VectorStoreUnavailable()
        upserted = 0
        for entry in entries:
            if entry.subject_id != subject_id:
                continue
            self._entries[(subject_id, entry.chunk_id)] = entry
            upserted += 1
        return VectorUpserted(chunk_count=upserted)

    async def replace_subject_index(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
    ) -> VectorUpsertResult:
        if self._unavailable:
            return VectorStoreUnavailable()
        self._entries = {key: entry for key, entry in self._entries.items() if key[0] != subject_id}
        return await self.upsert_chunks(subject_id=subject_id, entries=entries)

    async def search(
        self,
        *,
        subject_id: SubjectId,
        embedding: tuple[float, ...],
        limit: int,
    ) -> VectorSearchResult:
        if self._unavailable:
            return VectorStoreUnavailable()
        if limit <= 0:
            return VectorSearchCompleted(hits=())

        scored = [
            (
                _dot_product(embedding, entry.embedding),
                entry,
            )
            for (entry_subject_id, _), entry in self._entries.items()
            if entry_subject_id == subject_id
        ]
        scored.sort(key=lambda item: (-item[0], str(item[1].chunk_id)))
        return VectorSearchCompleted(
            hits=tuple(_hit(entry=entry, score=score) for score, entry in scored[:limit])
        )


def _dot_product(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    return sum(left_item * right_item for left_item, right_item in zip(left, right, strict=False))


def _hit(*, entry: VectorIndexEntry, score: float) -> VectorSearchHit:
    return VectorSearchHit(
        chunk_id=entry.chunk_id,
        subject_id=entry.subject_id,
        material_id=entry.material_id,
        source_version=entry.source_version,
        score=score,
    )
