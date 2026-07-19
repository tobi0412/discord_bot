"""Unit tests for SQLAlchemyDmDisambiguationStore using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from discord_bot.adapters.persistence.sqlalchemy_dm_disambiguation_store import (
    SqlAlchemyDmDisambiguationStore,
)
from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.turn import DmDisambiguationPending
from tests.helpers.async_sqlite import async_sqlite_session_factory


async def test_sqlalchemy_dm_disambiguation_store_saves_loads_and_clears_pending() -> None:
    now = datetime(2026, 7, 3, 12, 0, tzinfo=UTC)
    pending = DmDisambiguationPending(
        user_id=UserId("student-1"),
        original_message="¿Me ayudás?",
        candidate_subject_ids=(SubjectId("algebra"), SubjectId("structures")),
        expires_at=datetime(2026, 7, 3, 12, 30, tzinfo=UTC),
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        store = SqlAlchemyDmDisambiguationStore(
            async_sqlite_session_factory(Path(tmpdir) / "dm.db"),
            now=lambda: now,
        )

        await store.save_pending(pending)
        loaded = await store.load_pending(user_id=pending.user_id)
        await store.clear_pending(user_id=pending.user_id)
        cleared = await store.load_pending(user_id=pending.user_id)

    assert loaded == pending
    assert cleared is None


async def test_sqlalchemy_dm_disambiguation_store_discards_expired_pending() -> None:
    now = datetime(2026, 7, 3, 12, 31, tzinfo=UTC)
    pending = DmDisambiguationPending(
        user_id=UserId("student-1"),
        original_message="¿Me ayudás?",
        candidate_subject_ids=(SubjectId("algebra"),),
        expires_at=datetime(2026, 7, 3, 12, 30, tzinfo=UTC),
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        store = SqlAlchemyDmDisambiguationStore(
            async_sqlite_session_factory(Path(tmpdir) / "dm.db"),
            now=lambda: now,
        )

        await store.save_pending(pending)
        loaded = await store.load_pending(user_id=pending.user_id)

    assert loaded is None
