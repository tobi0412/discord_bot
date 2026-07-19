"""Unit tests for SqlAlchemyFeedbackStore using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.sqlalchemy_feedback_store import (
    SqlAlchemyFeedbackStore,
)
from discord_bot.domain.feedback import FeedbackAxis
from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.feedback_store import FeedbackEntryStored

SUBJECT = SubjectId("algebra")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)


async def test_feedback_store_persists_anonymized_entries_by_subject() -> None:
    times = iter((NOW - timedelta(days=10), NOW - timedelta(days=1), NOW))

    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'feedback.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyFeedbackStore(session, now=lambda: next(times))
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

        with Session(engine) as fresh_session:
            fresh_store = SqlAlchemyFeedbackStore(fresh_session)
            recent = await fresh_store.list_entries(
                subject_id=SUBJECT, since=NOW - timedelta(days=7)
            )

    assert isinstance(old, FeedbackEntryStored)
    assert [entry.body for entry in recent] == ["faltan ejemplos"]
    assert recent[0].axis is FeedbackAxis.MATERIAL
    assert recent[0].subject_id == SUBJECT
