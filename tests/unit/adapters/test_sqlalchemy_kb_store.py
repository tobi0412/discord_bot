"""Unit tests for SqlAlchemyKbStore using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from discord_bot.adapters.persistence.sqlalchemy_kb_store import SqlAlchemyKbStore
from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.kb_store import KbMaterialWritten
from tests.helpers.async_sqlite import async_sqlite_session_factory

SUBJECT = SubjectId("algebra")
TEACHER = UserId("teacher-1")


async def test_kb_store_versions_material_and_lists_by_subject() -> None:
    times = iter(
        (
            datetime(2026, 7, 8, 12, 0, tzinfo=UTC),
            datetime(2026, 7, 8, 13, 0, tzinfo=UTC),
            datetime(2026, 7, 8, 14, 0, tzinfo=UTC),
        )
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        session_factory = async_sqlite_session_factory(Path(tmpdir) / "kb.db")
        store = SqlAlchemyKbStore(session_factory, now=lambda: next(times))
        first = await store.add_material(
            subject_id=SUBJECT,
            content_text="Apunte de límites.",
            source_label="apunte.md",
            created_by=TEACHER,
        )
        second = await store.add_material(
            subject_id=SUBJECT,
            content_text="Guía de series.",
            source_label=None,
            created_by=TEACHER,
        )
        await store.add_material(
            subject_id=SubjectId("otra-materia"),
            content_text="Material ajeno.",
            source_label=None,
            created_by=TEACHER,
        )
        materials = await store.list_materials(subject_id=SUBJECT)

    assert isinstance(first, KbMaterialWritten)
    assert isinstance(second, KbMaterialWritten)
    assert first.material.source_version != second.material.source_version
    assert [material.content_text for material in materials] == [
        "Guía de series.",
        "Apunte de límites.",
    ]
    assert all(material.subject_id == SUBJECT for material in materials)


async def test_kb_store_preserves_obsolete_versions_across_sessions() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        session_factory = async_sqlite_session_factory(Path(tmpdir) / "kb.db")
        store = SqlAlchemyKbStore(session_factory)
        await store.add_material(
            subject_id=SUBJECT,
            content_text="Versión original del apunte.",
            source_label="apunte.md",
            created_by=TEACHER,
        )
        await store.add_material(
            subject_id=SUBJECT,
            content_text="Versión corregida del apunte.",
            source_label="apunte.md",
            created_by=TEACHER,
        )

        fresh_store = SqlAlchemyKbStore(session_factory)
        materials = await fresh_store.list_materials(subject_id=SUBJECT)

    assert len(materials) == 2
    contents = {material.content_text for material in materials}
    assert contents == {"Versión original del apunte.", "Versión corregida del apunte."}
