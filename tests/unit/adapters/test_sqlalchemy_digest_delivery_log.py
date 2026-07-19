"""Unit tests for SqlAlchemyDigestDeliveryLog using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

from discord_bot.adapters.persistence.sqlalchemy_digest_delivery_log import (
    SqlAlchemyDigestDeliveryLog,
)
from discord_bot.domain.models import SubjectId
from tests.helpers.async_sqlite import async_sqlite_session_factory

SUBJECT = SubjectId("algebra")
SLOT = date(2026, 7, 6)


async def test_recorded_delivery_survives_restart() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        session_factory = async_sqlite_session_factory(Path(tmpdir) / "digest.db")
        log = SqlAlchemyDigestDeliveryLog(session_factory)
        assert await log.was_sent(subject_id=SUBJECT, on_date=SLOT) is False
        await log.record_sent(subject_id=SUBJECT, on_date=SLOT)

        fresh_log = SqlAlchemyDigestDeliveryLog(session_factory)
        same_slot = await fresh_log.was_sent(subject_id=SUBJECT, on_date=SLOT)
        next_week = await fresh_log.was_sent(subject_id=SUBJECT, on_date=date(2026, 7, 13))
        other_subject = await fresh_log.was_sent(subject_id=SubjectId("otra"), on_date=SLOT)

    assert same_slot is True
    assert next_week is False
    assert other_subject is False
