"""KB material, chunk, and vector-index domain types."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from discord_bot.domain.models import (
    KbChunkId,
    KbMaterialId,
    SourceVersion,
    SubjectId,
    UserId,
)


@dataclass(frozen=True, slots=True)
class KbMaterial:
    """Versioned pedagogical material stored as canonical KB text."""

    material_id: KbMaterialId
    subject_id: SubjectId
    content_text: str
    source_label: str | None
    created_by: UserId
    created_at: datetime
    source_version: SourceVersion


@dataclass(frozen=True, slots=True)
class KbChunk:
    """Atomic canonical KB text unit that can be referenced by VectorStore."""

    chunk_id: KbChunkId
    subject_id: SubjectId
    material_id: KbMaterialId
    source_version: SourceVersion
    ordinal: int
    content_text: str
    citation_start: int | None = None
    citation_end: int | None = None


@dataclass(frozen=True, slots=True)
class VectorIndexEntry:
    """Non-canonical embedding record for one KB chunk."""

    chunk_id: KbChunkId
    subject_id: SubjectId
    material_id: KbMaterialId
    source_version: SourceVersion
    embedding: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class VectorSearchHit:
    """VectorStore search result that references canonical KB data."""

    chunk_id: KbChunkId
    subject_id: SubjectId
    material_id: KbMaterialId
    source_version: SourceVersion
    score: float


@dataclass(frozen=True, slots=True)
class VectorUpserted:
    """VectorStore upsert completed for a set of chunks."""

    chunk_count: int


@dataclass(frozen=True, slots=True)
class VectorSearchCompleted:
    """VectorStore search completed with ranked chunk references."""

    hits: tuple[VectorSearchHit, ...]


@dataclass(frozen=True, slots=True)
class VectorStoreUnavailable:
    """VectorStore could not run."""


VectorUpsertResult = VectorUpserted | VectorStoreUnavailable
VectorSearchResult = VectorSearchCompleted | VectorStoreUnavailable
