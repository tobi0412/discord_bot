"""KB chunk embedding and vector index rebuild over domain ports."""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.domain.kb import (
    KbMaterial,
    VectorIndexEntry,
    VectorUpserted,
)
from discord_bot.domain.kb_chunking import chunk_kb_material
from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingClient,
    TextEmbeddingsCreated,
)
from discord_bot.domain.ports.kb_store import KbStore
from discord_bot.domain.ports.vector_store import VectorStore

REBUILD_LOGICAL_CALLER = "kb.index_rebuild"
EMBEDDING_BATCH_SIZE = 8


async def embed_material_chunks(
    materials: tuple[KbMaterial, ...],
    *,
    embedding_client: TextEmbeddingClient,
    logical_caller: str,
    batch_size: int = EMBEDDING_BATCH_SIZE,
) -> tuple[VectorIndexEntry, ...] | None:
    """Chunk materials and embed them; ``None`` when embeddings cannot run."""
    chunks = tuple(chunk for material in materials for chunk in chunk_kb_material(material))
    if not chunks:
        return ()

    collected_embeddings: list[tuple[float, ...]] = []
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        embeddings = await embedding_client.embed_texts(
            texts=tuple(chunk.content_text for chunk in batch),
            logical_caller=logical_caller,
        )
        if not isinstance(embeddings, TextEmbeddingsCreated):
            return None
        if len(embeddings.embeddings) != len(batch):
            return None
        collected_embeddings.extend(embeddings.embeddings)

    return tuple(
        VectorIndexEntry(
            chunk_id=chunk.chunk_id,
            subject_id=chunk.subject_id,
            material_id=chunk.material_id,
            source_version=chunk.source_version,
            embedding=embedding,
        )
        for chunk, embedding in zip(chunks, collected_embeddings, strict=True)
    )


@dataclass(frozen=True, slots=True)
class KbIndexRebuilt:
    """The subject's vector index was recreated from canonical KB Store."""

    chunk_count: int


@dataclass(frozen=True, slots=True)
class KbIndexRebuildUnavailable:
    """Rebuild could not run; the existing index was left untouched."""


KbIndexRebuildResult = KbIndexRebuilt | KbIndexRebuildUnavailable


class KbVectorIndexRebuild:
    """Recreate one subject's vector index from canonical KB Store contents."""

    def __init__(
        self,
        *,
        kb_store: KbStore,
        vector_store: VectorStore,
        embedding_client: TextEmbeddingClient,
    ) -> None:
        self._kb_store = kb_store
        self._vector_store = vector_store
        self._embedding_client = embedding_client

    async def rebuild_subject(self, *, subject_id: SubjectId) -> KbIndexRebuildResult:
        materials = await self._kb_store.list_materials(subject_id=subject_id)
        entries = await embed_material_chunks(
            materials,
            embedding_client=self._embedding_client,
            logical_caller=REBUILD_LOGICAL_CALLER,
        )
        if entries is None:
            return KbIndexRebuildUnavailable()

        replaced = await self._vector_store.replace_subject_index(
            subject_id=subject_id,
            entries=entries,
        )
        if not isinstance(replaced, VectorUpserted):
            return KbIndexRebuildUnavailable()
        return KbIndexRebuilt(chunk_count=replaced.chunk_count)
