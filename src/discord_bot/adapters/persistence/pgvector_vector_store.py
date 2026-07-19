"""pgvector-backed implementation of the VectorStore port (ADR-0003)."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.session_locks import session_lock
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

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = session_lock(session)

    async def upsert_chunks(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
    ) -> VectorUpsertResult:
        async with self._lock:
            return await asyncio.to_thread(
                self._write_sync, subject_id=subject_id, entries=entries, replace=False
            )

    async def replace_subject_index(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
    ) -> VectorUpsertResult:
        async with self._lock:
            return await asyncio.to_thread(
                self._write_sync, subject_id=subject_id, entries=entries, replace=True
            )

    def _write_sync(
        self,
        *,
        subject_id: SubjectId,
        entries: tuple[VectorIndexEntry, ...],
        replace: bool,
    ) -> VectorUpsertResult:
        owned = tuple(entry for entry in entries if entry.subject_id == subject_id)
        try:
            if replace:
                self._session.execute(_DELETE_SUBJECT_SQL, {"subject_id": str(subject_id)})
            if owned:
                self._session.execute(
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
            self._session.commit()
        except SQLAlchemyError:
            logger.exception("vector index write failed")
            self._session.rollback()
            return VectorStoreUnavailable()
        return VectorUpserted(chunk_count=len(owned))

    async def search(
        self,
        *,
        subject_id: SubjectId,
        embedding: tuple[float, ...],
        limit: int,
    ) -> VectorSearchResult:
        if limit <= 0:
            return VectorSearchCompleted(hits=())
        async with self._lock:
            return await asyncio.to_thread(
                self._search_sync, subject_id=subject_id, embedding=embedding, limit=limit
            )

    def _search_sync(
        self,
        *,
        subject_id: SubjectId,
        embedding: tuple[float, ...],
        limit: int,
    ) -> VectorSearchResult:
        try:
            rows = self._session.execute(
                _SEARCH_SQL,
                {
                    "subject_id": str(subject_id),
                    "embedding": _embedding_literal(embedding),
                    "limit": limit,
                },
            ).all()
        except SQLAlchemyError:
            logger.exception("vector index search failed")
            self._session.rollback()
            return VectorStoreUnavailable()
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


def _embedding_literal(embedding: tuple[float, ...]) -> str:
    return "[" + ",".join(str(float(value)) for value in embedding) + "]"
