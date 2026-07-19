"""pgvector-backed implementation of the VectorStore port (ADR-0003)."""

from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from discord_bot.adapters.persistence.session_scope import AsyncSessionFactory, session_scope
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
    KbMaterialId,
    SourceVersion,
    SubjectId,
)
from discord_bot.domain.ports.vector_store import VectorStore

logger = logging.getLogger(__name__)

_UPSERT_SQL = text(
    """
    INSERT INTO vector_index_entries
        (chunk_id, subject_id, material_id, source_version, embedding)
    VALUES
        (:chunk_id, :subject_id, :material_id, :source_version, CAST(:embedding AS vector))
    ON CONFLICT (chunk_id) DO UPDATE SET
        subject_id = EXCLUDED.subject_id,
        material_id = EXCLUDED.material_id,
        source_version = EXCLUDED.source_version,
        embedding = EXCLUDED.embedding
    """
)

_DELETE_SUBJECT_SQL = text("DELETE FROM vector_index_entries WHERE subject_id = :subject_id")

# <=> is pgvector cosine distance; score is cosine similarity so higher is better.
_SEARCH_SQL = text(
    """
    SELECT
        chunk_id,
        subject_id,
        material_id,
        source_version,
        1 - (embedding <=> CAST(:embedding AS vector)) AS score
    FROM vector_index_entries
    WHERE subject_id = :subject_id
    ORDER BY score DESC, chunk_id ASC
    LIMIT :limit
    """
)


class PgVectorVectorStore(VectorStore):
    """Subject-partitioned exact cosine search over the pgvector index table."""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def upsert_chunks(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
    ) -> VectorUpsertResult:
        return await self._write(subject_id=subject_id, entries=entries, replace=False)

    async def replace_subject_index(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
    ) -> VectorUpsertResult:
        return await self._write(subject_id=subject_id, entries=entries, replace=True)

    async def _write(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
        replace: bool,
    ) -> VectorUpsertResult:
        owned = tuple(entry for entry in entries if entry.subject_id == subject_id)
        try:
            async with session_scope(self._session_factory) as session:
                if replace:
                    await session.execute(_DELETE_SUBJECT_SQL, {"subject_id": str(subject_id)})
                if owned:
                    await session.execute(
                        _UPSERT_SQL,
                        [
                            {
                                "chunk_id": str(entry.chunk_id),
                                "subject_id": str(entry.subject_id),
                                "material_id": str(entry.material_id),
                                "source_version": str(entry.source_version),
                                "embedding": _embedding_literal(entry.embedding),
                            }
                            for entry in owned
                        ],
                    )
                return VectorUpserted(chunk_count=len(owned))
        except SQLAlchemyError:
            logger.exception("vector index write failed")
            return VectorStoreUnavailable()

    async def search(
        self,
        *,
        subject_id: SubjectId,
        embedding: tuple[float, ...],
        limit: int,
    ) -> VectorSearchResult:
        if limit <= 0:
            return VectorSearchCompleted(hits=())
        try:
            async with session_scope(self._session_factory) as session:
                result = await session.execute(
                    _SEARCH_SQL,
                    {
                        "subject_id": str(subject_id),
                        "embedding": _embedding_literal(embedding),
                        "limit": limit,
                    },
                )
                rows = result.all()
                return VectorSearchCompleted(
                    hits=tuple(
                        VectorSearchHit(
                            chunk_id=KbChunkId(row.chunk_id),
                            subject_id=SubjectId(row.subject_id),
                            material_id=KbMaterialId(row.material_id),
                            source_version=SourceVersion(row.source_version),
                            score=float(row.score),
                        )
                        for row in rows
                    )
                )
        except SQLAlchemyError:
            logger.exception("vector index search failed")
            return VectorStoreUnavailable()


def _embedding_literal(embedding: tuple[float, ...]) -> str:
    return "[" + ",".join(str(float(value)) for value in embedding) + "]"
