"""Tests for deterministic KB material chunking."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.kb_chunking import chunk_kb_material
from discord_bot.domain.models import (
    KbChunkId,
    KbMaterialId,
    SourceVersion,
    SubjectId,
    UserId,
)


def test_chunk_kb_material_is_rebuildable_from_canonical_material() -> None:
    material = KbMaterial(
        material_id=KbMaterialId("material-1"),
        subject_id=SubjectId("algebra"),
        content_text="Primer párrafo.\n\nSegundo párrafo.",
        source_label="apunte.md",
        created_by=UserId("teacher-1"),
        created_at=datetime(2026, 7, 10, 12, 0, tzinfo=UTC),
        source_version=SourceVersion("source-v1"),
    )

    first = chunk_kb_material(material)
    rebuilt = chunk_kb_material(material)

    assert first == rebuilt
    assert tuple(chunk.chunk_id for chunk in first) == (KbChunkId("material-1:0"),)
    assert first[0].content_text == "Primer párrafo.\n\nSegundo párrafo."
    assert first[0].citation_start == 0
    assert first[0].citation_end == len(material.content_text)
