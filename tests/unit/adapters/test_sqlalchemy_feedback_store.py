"""Unit tests for SqlAlchemyFeedbackStore using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from discord_bot.adapters.persistence.sqlalchemy_feedback_store import (
    SqlAlchemyFeedbackStore,
)
from discord_bot.domain.feedback import FeedbackAxis
from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.feedback_store import FeedbackEntryStored
from tests.helpers.async_sqlite import async_sqlite_session_factory

SUBJECT = SubjectId("algebra")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)


async def test_feedback_store_persists_anonymized_entries_by_subject() -> None:
    times = iter((NOW - timedelta(days=10), NOW - timedelta(days=1), NOW))

    with tempfile.TemporaryDirectory() as tmpdir:
        session_factory = async_sqlite_session_factory(Path(tmpdir) / "feedback.db")
        store = SqlAlchemyFeedbackStore(session_factory, now=lambda: next(times))
        old = await store.add_entry(
            subject_id=SUBJECT,
            axis=FeedbackAxis.CURSADA,
            body="feedback viejo",
            hostile=False,
        )
        await store.add_entry(
            subject_id=SUBJECT,
            axis=FeedbackAxis.MATERIAL,
            body="faltan ejemplos",
            hostile=False,
        )
        await store.add_entry(
            subject_id=SubjectId("otra-materia"),
            axis=FeedbackAxis.CURSADA,
            body="feedback ajeno",
            hostile=False,
        )

        fresh_store = SqlAlchemyFeedbackStore(session_factory)
        recent = await fresh_store.list_entries(subject_id=SUBJECT, since=NOW - timedelta(days=7))

    assert isinstance(old, FeedbackEntryStored)
    assert [entry.body for entry in recent] == ["faltan ejemplos"]
    assert recent[0].axis is FeedbackAxis.MATERIAL
    assert recent[0].subject_id == SUBJECT
