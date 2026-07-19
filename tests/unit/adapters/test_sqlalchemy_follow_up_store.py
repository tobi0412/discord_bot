"""Unit tests for SqlAlchemyFollowUpStore using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.sqlalchemy_follow_up_store import (
    SqlAlchemyFollowUpStore,
)
from discord_bot.domain.models import (
    SubjectId,
    UserId,
)

SUBJECT = SubjectId("algebra")
STUDENT = UserId("student-1")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)


async def test_preferences_default_to_disabled() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'followup.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyFollowUpStore(session)
            preferences = await store.get_preferences(user_id=STUDENT, subject_id=SUBJECT)

    assert preferences.follow_up_enabled is True
    assert preferences.dm_contactable is False
    assert preferences.last_contact_at is None


async def test_opt_in_and_contact_survive_restart() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'followup.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyFollowUpStore(session)
            await store.set_follow_up(
                user_id=STUDENT, subject_id=SUBJECT, enabled=True, dm_contactable=True
            )
            await store.record_contact(user_id=STUDENT, subject_id=SUBJECT, at=NOW)

        with Session(engine) as fresh_session:
            fresh_store = SqlAlchemyFollowUpStore(fresh_session)
            preferences = await fresh_store.get_preferences(user_id=STUDENT, subject_id=SUBJECT)

    assert preferences.follow_up_enabled is True
    assert preferences.dm_contactable is True
    assert preferences.last_contact_at == NOW


async def test_opt_out_preserves_contact_history() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'followup.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyFollowUpStore(session)
            await store.set_follow_up(
                user_id=STUDENT, subject_id=SUBJECT, enabled=True, dm_contactable=True
            )
            await store.record_contact(user_id=STUDENT, subject_id=SUBJECT, at=NOW)
            await store.set_follow_up(
                user_id=STUDENT, subject_id=SUBJECT, enabled=False, dm_contactable=True
            )
            preferences = await store.get_preferences(user_id=STUDENT, subject_id=SUBJECT)

    assert preferences.follow_up_enabled is False
    assert preferences.last_contact_at == NOW
