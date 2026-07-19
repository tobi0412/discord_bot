"""Deterministic KB material chunking for semantic retrieval."""

from __future__ import annotations

from discord_bot.domain.kb import (
    KbChunk,
    KbMaterial,
)
from discord_bot.domain.models import KbChunkId

MAX_CHUNK_CHARS = 1200


def chunk_kb_material(material: KbMaterial) -> tuple[KbChunk, ...]:
    """Split one canonical KB material into rebuildable chunks."""
    text = material.content_text.strip()
    if not text:
        return ()

    chunks: list[KbChunk] = []
    start = 0
    ordinal = 0
    while start < len(text):
        end = min(start + MAX_CHUNK_CHARS, len(text))
        if end < len(text):
            boundary = text.rfind("\n\n", start, end)
            if boundary > start:
                end = boundary
        chunk_text = text[start:end].strip()
        if chunk_text:
            chunks.append(
                KbChunk(
                    chunk_id=KbChunkId(f"{material.material_id}:{ordinal}"),
                    subject_id=material.subject_id,
                    material_id=material.material_id,
                    source_version=material.source_version,
                    ordinal=ordinal,
                    content_text=chunk_text,
                    citation_start=start,
                    citation_end=end,
                )
            )
            ordinal += 1
        start = end
        while start < len(text) and text[start].isspace():
            start += 1
    return tuple(chunks)
