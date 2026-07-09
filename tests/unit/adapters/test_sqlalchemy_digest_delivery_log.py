"""Unit tests for SqlAlchemyDigestDeliveryLog using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.sqlalchemy_digest_delivery_log import (
    SqlAlchemyDigestDeliveryLog,
)
from discord_bot.domain.models import SubjectId

SUBJECT = SubjectId("algebra")
SLOT = date(2026, 7, 6)


async def test_recorded_delivery_survives_restart() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'digest.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            log = SqlAlchemyDigestDeliveryLog(session)
            assert await log.was_sent(subject_id=SUBJECT, on_date=SLOT) is False
            await log.record_sent(subject_id=SUBJECT, on_date=SLOT)

        with Session(engine) as fresh_session:
            fresh_log = SqlAlchemyDigestDeliveryLog(fresh_session)
            same_slot = await fresh_log.was_sent(subject_id=SUBJECT, on_date=SLOT)
            next_week = await fresh_log.was_sent(subject_id=SUBJECT, on_date=date(2026, 7, 13))
            other_subject = await fresh_log.was_sent(subject_id=SubjectId("otra"), on_date=SLOT)

    assert same_slot is True
    assert next_week is False
    assert other_subject is False
