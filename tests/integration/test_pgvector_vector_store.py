"""Integration tests for the pgvector-backed VectorStore adapter.

These need a live PostgreSQL with the pgvector extension available
(e.g. the docker-compose ``postgres`` service). Set
``PGVECTOR_DATABASE_URL`` to run them; they are skipped otherwise.
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.pgvector_vector_store import PgVectorVectorStore
from discord_bot.domain.kb import (
    VectorIndexEntry,
    VectorSearchCompleted,
    VectorUpserted,
)
from discord_bot.domain.models import (
    KbChunkId,
    KbMaterialId,
    SourceVersion,
    SubjectId,
)

_DATABASE_URL = os.environ.get("PGVECTOR_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(_DATABASE_URL is None, reason="PGVECTOR_DATABASE_URL not set"),
]


def _entry(
    *,
    subject_id: SubjectId,
    chunk_id: str,
    embedding: tuple[float, ...],
) -> VectorIndexEntry:
    return VectorIndexEntry(
        chunk_id=KbChunkId(chunk_id),
        subject_id=subject_id,
        material_id=KbMaterialId("material-1"),
        source_version=SourceVersion("source-v1"),
        embedding=embedding,
    )


@pytest.fixture()
def pg_session() -> Session:
    assert _DATABASE_URL is not None
    upgrade_to_head(_DATABASE_URL)
    engine = create_engine(_DATABASE_URL)
    with Session(engine) as session:
        yield session
        session.rollback()
        session.execute(text("DELETE FROM vector_index_entries"))
        session.commit()
    engine.dispose()


async def test_pgvector_store_upserts_and_ranks_by_cosine_similarity(
    pg_session: Session,
) -> None:
    subject = SubjectId(f"subject-{uuid.uuid4().hex[:8]}")
    store = PgVectorVectorStore(pg_session)

    written = await store.upsert_chunks(
        subject_id=subject,
        entries=(
            _entry(subject_id=subject, chunk_id="far", embedding=(0.0, 1.0)),
            _entry(subject_id=subject, chunk_id="near", embedding=(1.0, 0.1)),
        ),
    )
    result = await store.search(subject_id=subject, embedding=(1.0, 0.0), limit=5)

    assert written == VectorUpserted(chunk_count=2)
    assert isinstance(result, VectorSearchCompleted)
    assert tuple(str(hit.chunk_id) for hit in result.hits) == ("near", "far")
    assert result.hits[0].score > result.hits[1].score
    assert str(result.hits[0].material_id) == "material-1"
    assert str(result.hits[0].source_version) == "source-v1"


async def test_pgvector_store_search_is_partitioned_by_subject(pg_session: Session) -> None:
    algebra = SubjectId(f"algebra-{uuid.uuid4().hex[:8]}")
    calculus = SubjectId(f"calculus-{uuid.uuid4().hex[:8]}")
    store = PgVectorVectorStore(pg_session)

    await store.upsert_chunks(
        subject_id=algebra,
        entries=(_entry(subject_id=algebra, chunk_id="algebra-chunk", embedding=(1.0, 0.0)),),
    )
    await store.upsert_chunks(
        subject_id=calculus,
        entries=(_entry(subject_id=calculus, chunk_id="calculus-chunk", embedding=(1.0, 0.0)),),
    )

    result = await store.search(subject_id=algebra, embedding=(1.0, 0.0), limit=5)

    assert isinstance(result, VectorSearchCompleted)
    assert tuple(str(hit.chunk_id) for hit in result.hits) == ("algebra-chunk",)


async def test_pgvector_store_skips_entries_for_other_subjects(pg_session: Session) -> None:
    algebra = SubjectId(f"algebra-{uuid.uuid4().hex[:8]}")
    calculus = SubjectId(f"calculus-{uuid.uuid4().hex[:8]}")
    store = PgVectorVectorStore(pg_session)

    written = await store.upsert_chunks(
        subject_id=algebra,
        entries=(
            _entry(subject_id=algebra, chunk_id="owned", embedding=(1.0, 0.0)),
            _entry(subject_id=calculus, chunk_id="foreign", embedding=(1.0, 0.0)),
        ),
    )
    foreign = await store.search(subject_id=calculus, embedding=(1.0, 0.0), limit=5)

    assert written == VectorUpserted(chunk_count=1)
    assert foreign == VectorSearchCompleted(hits=())


async def test_pgvector_store_replace_subject_index_drops_stale_entries(
    pg_session: Session,
) -> None:
    algebra = SubjectId(f"algebra-{uuid.uuid4().hex[:8]}")
    calculus = SubjectId(f"calculus-{uuid.uuid4().hex[:8]}")
    store = PgVectorVectorStore(pg_session)

    await store.upsert_chunks(
        subject_id=algebra,
        entries=(_entry(subject_id=algebra, chunk_id="stale", embedding=(1.0, 0.0)),),
    )
    await store.upsert_chunks(
        subject_id=calculus,
        entries=(_entry(subject_id=calculus, chunk_id="other", embedding=(1.0, 0.0)),),
    )

    replaced = await store.replace_subject_index(
        subject_id=algebra,
        entries=(_entry(subject_id=algebra, chunk_id="fresh", embedding=(0.5, 0.5)),),
    )
    algebra_hits = await store.search(subject_id=algebra, embedding=(1.0, 0.0), limit=5)
    calculus_hits = await store.search(subject_id=calculus, embedding=(1.0, 0.0), limit=5)

    assert replaced == VectorUpserted(chunk_count=1)
    assert isinstance(algebra_hits, VectorSearchCompleted)
    assert tuple(str(hit.chunk_id) for hit in algebra_hits.hits) == ("fresh",)
    assert isinstance(calculus_hits, VectorSearchCompleted)
    assert tuple(str(hit.chunk_id) for hit in calculus_hits.hits) == ("other",)


async def test_pgvector_store_upsert_replaces_existing_chunk_embedding(
    pg_session: Session,
) -> None:
    subject = SubjectId(f"subject-{uuid.uuid4().hex[:8]}")
    store = PgVectorVectorStore(pg_session)

    await store.upsert_chunks(
        subject_id=subject,
        entries=(_entry(subject_id=subject, chunk_id="same", embedding=(0.0, 1.0)),),
    )
    rewritten = await store.upsert_chunks(
        subject_id=subject,
        entries=(_entry(subject_id=subject, chunk_id="same", embedding=(1.0, 0.0)),),
    )
    result = await store.search(subject_id=subject, embedding=(1.0, 0.0), limit=1)

    assert rewritten == VectorUpserted(chunk_count=1)
    assert isinstance(result, VectorSearchCompleted)
    assert result.hits[0].score == pytest.approx(1.0)
