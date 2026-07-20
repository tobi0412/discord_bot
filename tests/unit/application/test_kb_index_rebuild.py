"""Behavior tests for the KB vector index rebuild path (fakes only)."""

from __future__ import annotations

from discord_bot.application.kb_indexing import (
    EMBEDDING_BATCH_SIZE,
    KbIndexRebuildUnavailable,
    KbIndexRebuilt,
    KbVectorIndexRebuild,
    embed_material_chunks,
)
from discord_bot.domain.kb import (
    VectorIndexEntry,
    VectorSearchCompleted,
)
from discord_bot.domain.models import (
    KbChunkId,
    KbMaterialId,
    SourceVersion,
    SubjectId,
    UserId,
)
from tests.fakes.embedding_client import FakeTextEmbeddingClient
from tests.fakes.kb_store import FakeKbStore
from tests.fakes.vector_store import FakeVectorStore

ALGEBRA = SubjectId("algebra")
CALCULUS = SubjectId("calculus")
TEACHER = UserId("teacher-1")


def _service(
    *,
    kb_store: FakeKbStore,
    vector_store: FakeVectorStore,
    embedding_client: FakeTextEmbeddingClient | None = None,
) -> KbVectorIndexRebuild:
    return KbVectorIndexRebuild(
        kb_store=kb_store,
        vector_store=vector_store,
        embedding_client=embedding_client or FakeTextEmbeddingClient(),
    )


def _stale_entry(*, subject_id: SubjectId, chunk_id: str) -> VectorIndexEntry:
    return VectorIndexEntry(
        chunk_id=KbChunkId(chunk_id),
        subject_id=subject_id,
        material_id=KbMaterialId("stale-material"),
        source_version=SourceVersion("stale-v1"),
        embedding=(1.0, 0.0, 0.0),
    )


async def test_rebuild_indexes_all_subject_materials_from_kb_store() -> None:
    kb_store = FakeKbStore()
    await kb_store.add_material(
        subject_id=ALGEBRA,
        content_text="Apunte sobre límites y continuidad.",
        source_label="apunte.md",
        created_by=TEACHER,
    )
    await kb_store.add_material(
        subject_id=ALGEBRA,
        content_text="Guía de series numéricas.",
        source_label=None,
        created_by=TEACHER,
    )
    vector_store = FakeVectorStore()

    result = await _service(kb_store=kb_store, vector_store=vector_store).rebuild_subject(
        subject_id=ALGEBRA
    )

    assert result == KbIndexRebuilt(chunk_count=2)
    search = await vector_store.search(subject_id=ALGEBRA, embedding=(1.0, 0.0, 0.0), limit=10)
    assert isinstance(search, VectorSearchCompleted)
    assert {str(hit.material_id) for hit in search.hits} == {"kb-1", "kb-2"}


async def test_rebuild_replaces_stale_entries_for_the_subject() -> None:
    kb_store = FakeKbStore()
    await kb_store.add_material(
        subject_id=ALGEBRA,
        content_text="Material vigente.",
        source_label=None,
        created_by=TEACHER,
    )
    vector_store = FakeVectorStore()
    await vector_store.upsert_chunks(
        subject_id=ALGEBRA,
        entries=(_stale_entry(subject_id=ALGEBRA, chunk_id="stale-material:0"),),
    )

    result = await _service(kb_store=kb_store, vector_store=vector_store).rebuild_subject(
        subject_id=ALGEBRA
    )

    assert result == KbIndexRebuilt(chunk_count=1)
    search = await vector_store.search(subject_id=ALGEBRA, embedding=(1.0, 0.0, 0.0), limit=10)
    assert isinstance(search, VectorSearchCompleted)
    assert {str(hit.chunk_id) for hit in search.hits} == {"kb-1:0"}


async def test_rebuild_does_not_touch_other_subjects() -> None:
    kb_store = FakeKbStore()
    await kb_store.add_material(
        subject_id=ALGEBRA,
        content_text="Material de álgebra.",
        source_label=None,
        created_by=TEACHER,
    )
    vector_store = FakeVectorStore()
    await vector_store.upsert_chunks(
        subject_id=CALCULUS,
        entries=(_stale_entry(subject_id=CALCULUS, chunk_id="calculus-chunk"),),
    )

    await _service(kb_store=kb_store, vector_store=vector_store).rebuild_subject(subject_id=ALGEBRA)

    search = await vector_store.search(subject_id=CALCULUS, embedding=(1.0, 0.0, 0.0), limit=10)
    assert isinstance(search, VectorSearchCompleted)
    assert {str(hit.chunk_id) for hit in search.hits} == {"calculus-chunk"}


async def test_rebuild_of_empty_kb_clears_the_subject_index() -> None:
    kb_store = FakeKbStore()
    vector_store = FakeVectorStore()
    await vector_store.upsert_chunks(
        subject_id=ALGEBRA,
        entries=(_stale_entry(subject_id=ALGEBRA, chunk_id="stale-material:0"),),
    )

    result = await _service(kb_store=kb_store, vector_store=vector_store).rebuild_subject(
        subject_id=ALGEBRA
    )

    assert result == KbIndexRebuilt(chunk_count=0)
    search = await vector_store.search(subject_id=ALGEBRA, embedding=(1.0, 0.0, 0.0), limit=10)
    assert search == VectorSearchCompleted(hits=())


async def test_rebuild_fails_safely_when_embeddings_unavailable() -> None:
    kb_store = FakeKbStore()
    await kb_store.add_material(
        subject_id=ALGEBRA,
        content_text="Material vigente.",
        source_label=None,
        created_by=TEACHER,
    )
    vector_store = FakeVectorStore()
    await vector_store.upsert_chunks(
        subject_id=ALGEBRA,
        entries=(_stale_entry(subject_id=ALGEBRA, chunk_id="stale-material:0"),),
    )

    result = await _service(
        kb_store=kb_store,
        vector_store=vector_store,
        embedding_client=FakeTextEmbeddingClient(unavailable=True),
    ).rebuild_subject(subject_id=ALGEBRA)

    assert result == KbIndexRebuildUnavailable()
    search = await vector_store.search(subject_id=ALGEBRA, embedding=(1.0, 0.0, 0.0), limit=10)
    assert isinstance(search, VectorSearchCompleted)
    assert {str(hit.chunk_id) for hit in search.hits} == {"stale-material:0"}


async def test_rebuild_fails_safely_when_vector_store_unavailable() -> None:
    kb_store = FakeKbStore()
    await kb_store.add_material(
        subject_id=ALGEBRA,
        content_text="Material vigente.",
        source_label=None,
        created_by=TEACHER,
    )

    result = await _service(
        kb_store=kb_store,
        vector_store=FakeVectorStore(unavailable=True),
    ).rebuild_subject(subject_id=ALGEBRA)

    assert result == KbIndexRebuildUnavailable()


async def test_embed_material_chunks_batches_large_materials() -> None:
    kb_store = FakeKbStore()
    paragraph = "Apunte sobre límites y continuidad. " * 400
    await kb_store.add_material(
        subject_id=ALGEBRA,
        content_text=paragraph,
        source_label="apunte.md",
        created_by=TEACHER,
    )
    material = (await kb_store.list_materials(subject_id=ALGEBRA))[0]
    embedding_client = FakeTextEmbeddingClient()

    entries = await embed_material_chunks(
        (material,),
        embedding_client=embedding_client,
        logical_caller="test",
        batch_size=EMBEDDING_BATCH_SIZE,
    )

    assert entries is not None
    assert len(entries) > EMBEDDING_BATCH_SIZE
    assert len(embedding_client.requests) > 1
