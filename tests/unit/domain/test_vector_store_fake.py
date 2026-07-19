"""Behavior tests for the in-memory VectorStore fake."""

from __future__ import annotations

from discord_bot.domain.kb import (
    KbChunk,
    VectorIndexEntry,
    VectorSearchCompleted,
    VectorSearchHit,
    VectorStoreUnavailable,
    VectorUpserted,
)
from discord_bot.domain.models import (
    KbChunkId,
    KbMaterialId,
    SourceVersion,
    SubjectId,
)
from tests.fakes.vector_store import FakeVectorStore

ALGEBRA = SubjectId("algebra")
CALCULUS = SubjectId("calculus")


def test_kb_chunk_holds_canonical_text_but_vector_hit_only_references_it() -> None:
    chunk = KbChunk(
        chunk_id=KbChunkId("chunk-1"),
        subject_id=ALGEBRA,
        material_id=KbMaterialId("material-1"),
        source_version=SourceVersion("source-v1"),
        ordinal=0,
        content_text="Una función es continua cuando su límite coincide con su valor.",
        citation_start=10,
        citation_end=72,
    )
    hit = VectorSearchHit(
        chunk_id=chunk.chunk_id,
        subject_id=chunk.subject_id,
        material_id=chunk.material_id,
        source_version=chunk.source_version,
        score=0.87,
    )

    assert chunk.content_text.startswith("Una función")
    assert not hasattr(hit, "content_text")


async def test_fake_vector_store_searches_only_within_subject() -> None:
    store = FakeVectorStore()
    await store.upsert_chunks(
        subject_id=ALGEBRA,
        entries=(
            _entry(
                chunk_id=KbChunkId("algebra-continuity"),
                subject_id=ALGEBRA,
                embedding=(1.0, 0.0),
            ),
        ),
    )
    await store.upsert_chunks(
        subject_id=CALCULUS,
        entries=(
            _entry(
                chunk_id=KbChunkId("calculus-continuity"),
                subject_id=CALCULUS,
                embedding=(1.0, 0.0),
            ),
        ),
    )

    result = await store.search(subject_id=ALGEBRA, embedding=(1.0, 0.0), limit=5)

    assert result == VectorSearchCompleted(
        hits=(
            VectorSearchHit(
                chunk_id=KbChunkId("algebra-continuity"),
                subject_id=ALGEBRA,
                material_id=KbMaterialId("material-1"),
                source_version=SourceVersion("source-v1"),
                score=1.0,
            ),
        )
    )


async def test_fake_vector_store_returns_stable_score_ranking() -> None:
    store = FakeVectorStore()
    await store.upsert_chunks(
        subject_id=ALGEBRA,
        entries=(
            _entry(chunk_id=KbChunkId("second"), subject_id=ALGEBRA, embedding=(0.4, 0.0)),
            _entry(chunk_id=KbChunkId("first"), subject_id=ALGEBRA, embedding=(0.9, 0.0)),
            _entry(chunk_id=KbChunkId("tie-a"), subject_id=ALGEBRA, embedding=(0.7, 0.0)),
            _entry(chunk_id=KbChunkId("tie-b"), subject_id=ALGEBRA, embedding=(0.7, 0.0)),
        ),
    )

    result = await store.search(subject_id=ALGEBRA, embedding=(1.0, 0.0), limit=3)

    assert isinstance(result, VectorSearchCompleted)
    assert tuple(hit.chunk_id for hit in result.hits) == (
        KbChunkId("first"),
        KbChunkId("tie-a"),
        KbChunkId("tie-b"),
    )
    assert tuple(hit.score for hit in result.hits) == (0.9, 0.7, 0.7)


async def test_fake_vector_store_replaces_existing_chunk_embedding() -> None:
    store = FakeVectorStore()
    await store.upsert_chunks(
        subject_id=ALGEBRA,
        entries=(_entry(chunk_id=KbChunkId("same"), subject_id=ALGEBRA, embedding=(0.1, 0.0)),),
    )

    result = await store.upsert_chunks(
        subject_id=ALGEBRA,
        entries=(_entry(chunk_id=KbChunkId("same"), subject_id=ALGEBRA, embedding=(1.0, 0.0)),),
    )
    search = await store.search(subject_id=ALGEBRA, embedding=(1.0, 0.0), limit=5)

    assert result == VectorUpserted(chunk_count=1)
    assert isinstance(search, VectorSearchCompleted)
    assert search.hits == (
        VectorSearchHit(
            chunk_id=KbChunkId("same"),
            subject_id=ALGEBRA,
            material_id=KbMaterialId("material-1"),
            source_version=SourceVersion("source-v1"),
            score=1.0,
        ),
    )


async def test_fake_vector_store_can_report_unavailable() -> None:
    store = FakeVectorStore(unavailable=True)

    write = await store.upsert_chunks(
        subject_id=ALGEBRA,
        entries=(_entry(chunk_id=KbChunkId("chunk-1"), subject_id=ALGEBRA, embedding=(1.0, 0.0)),),
    )
    search = await store.search(subject_id=ALGEBRA, embedding=(1.0, 0.0), limit=5)
    replace = await store.replace_subject_index(subject_id=ALGEBRA, entries=())

    assert write == VectorStoreUnavailable()
    assert search == VectorStoreUnavailable()
    assert replace == VectorStoreUnavailable()


async def test_fake_vector_store_replace_drops_stale_subject_entries_only() -> None:
    store = FakeVectorStore()
    await store.upsert_chunks(
        subject_id=ALGEBRA,
        entries=(_entry(chunk_id=KbChunkId("stale"), subject_id=ALGEBRA, embedding=(1.0, 0.0)),),
    )
    await store.upsert_chunks(
        subject_id=CALCULUS,
        entries=(_entry(chunk_id=KbChunkId("other"), subject_id=CALCULUS, embedding=(1.0, 0.0)),),
    )

    replaced = await store.replace_subject_index(
        subject_id=ALGEBRA,
        entries=(_entry(chunk_id=KbChunkId("fresh"), subject_id=ALGEBRA, embedding=(0.5, 0.0)),),
    )
    algebra_search = await store.search(subject_id=ALGEBRA, embedding=(1.0, 0.0), limit=5)
    calculus_search = await store.search(subject_id=CALCULUS, embedding=(1.0, 0.0), limit=5)

    assert replaced == VectorUpserted(chunk_count=1)
    assert isinstance(algebra_search, VectorSearchCompleted)
    assert tuple(hit.chunk_id for hit in algebra_search.hits) == (KbChunkId("fresh"),)
    assert isinstance(calculus_search, VectorSearchCompleted)
    assert tuple(hit.chunk_id for hit in calculus_search.hits) == (KbChunkId("other"),)


def _entry(
    *,
    chunk_id: KbChunkId,
    subject_id: SubjectId,
    embedding: tuple[float, ...],
) -> VectorIndexEntry:
    return VectorIndexEntry(
        chunk_id=chunk_id,
        subject_id=subject_id,
        material_id=KbMaterialId("material-1"),
        source_version=SourceVersion("source-v1"),
        embedding=embedding,
    )
