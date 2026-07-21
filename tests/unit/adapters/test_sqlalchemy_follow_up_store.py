"""Unit tests for SqlAlchemyFollowUpStore using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from discord_bot.adapters.persistence.sqlalchemy_follow_up_store import (
    SqlAlchemyFollowUpStore,
)
from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from tests.helpers.async_sqlite import async_sqlite_session_factory

SUBJECT = SubjectId("algebra")
STUDENT = UserId("student-1")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)


async def test_preferences_default_to_disabled() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SqlAlchemyFollowUpStore(async_sqlite_session_factory(Path(tmpdir) / "followup.db"))
        preferences = await store.get_preferences(user_id=STUDENT, subject_id=SUBJECT)

    assert preferences.follow_up_enabled is True
    assert preferences.dm_contactable is False
    assert preferences.last_contact_at is None


async def test_opt_in_and_contact_survive_restart() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        session_factory = async_sqlite_session_factory(Path(tmpdir) / "followup.db")
        store = SqlAlchemyFollowUpStore(session_factory)
        await store.set_follow_up(
            user_id=STUDENT, subject_id=SUBJECT, enabled=True, dm_contactable=True
        )
        await store.record_contact(user_id=STUDENT, subject_id=SUBJECT, at=NOW)

        fresh_store = SqlAlchemyFollowUpStore(session_factory)
        preferences = await fresh_store.get_preferences(user_id=STUDENT, subject_id=SUBJECT)

    assert preferences.follow_up_enabled is True
    assert preferences.dm_contactable is True
    assert preferences.last_contact_at == NOW


async def test_opt_out_preserves_contact_history() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SqlAlchemyFollowUpStore(async_sqlite_session_factory(Path(tmpdir) / "followup.db"))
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


async def test_list_contactable_returns_only_opted_in_dm_users() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SqlAlchemyFollowUpStore(async_sqlite_session_factory(Path(tmpdir) / "followup.db"))
        await store.set_follow_up(
            user_id=STUDENT, subject_id=SUBJECT, enabled=True, dm_contactable=True
        )
        await store.set_follow_up(
            user_id=UserId("student-2"),
            subject_id=SUBJECT,
            enabled=True,
            dm_contactable=False,
        )
        await store.set_follow_up(
            user_id=UserId("student-3"),
            subject_id=SUBJECT,
            enabled=False,
            dm_contactable=True,
        )
        await store.set_follow_up(
            user_id=UserId("other-subject"),
            subject_id=SubjectId("analisis"),
            enabled=True,
            dm_contactable=True,
        )

        contactable = await store.list_contactable(subject_id=SUBJECT)

    assert contactable == (STUDENT,)
