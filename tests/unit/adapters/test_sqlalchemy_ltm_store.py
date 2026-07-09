"""Unit tests for SqlAlchemyLtmStore using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.sqlalchemy_ltm_store import SqlAlchemyLtmStore
from discord_bot.domain.models import LtmFact, SubjectId, UserId

SUBJECT = SubjectId("algebra")
USER = UserId("student-1")


def _fact(*, topic: str, closed_at: datetime) -> LtmFact:
    return LtmFact(
        user_id=USER,
        subject_id=SUBJECT,
        topic=topic,
        session_closed_at=closed_at,
    )


async def test_facts_survive_restart_and_feed_follow_up_opportunities() -> None:
    now = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)

    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'ltm.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyLtmStore(session)
            await store.record_fact(
                _fact(topic="límites", closed_at=datetime(2026, 7, 5, 10, 0, tzinfo=UTC))
            )
            await store.record_fact(
                _fact(topic="series", closed_at=datetime(2026, 7, 6, 10, 0, tzinfo=UTC))
            )

        with Session(engine) as fresh_session:
            fresh_store = SqlAlchemyLtmStore(fresh_session)
            latest = await fresh_store.latest_topic(user_id=USER, subject_id=SUBJECT)
            opportunities = await fresh_store.list_follow_up_opportunities(
                subject_id=SUBJECT, now=now
            )

    assert latest is not None
    assert latest.topic == "series"
    assert {item.topic for item in opportunities} == {"límites", "series"}


async def test_clear_facts_wipes_only_that_partition() -> None:
    now = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)
    other_user = UserId("student-2")

    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'ltm.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyLtmStore(session)
            await store.record_fact(
                _fact(topic="límites", closed_at=datetime(2026, 7, 5, 10, 0, tzinfo=UTC))
            )
            await store.record_fact(
                LtmFact(
                    user_id=other_user,
                    subject_id=SUBJECT,
                    topic="series",
                    session_closed_at=datetime(2026, 7, 6, 10, 0, tzinfo=UTC),
                )
            )
            await store.clear_facts(user_id=USER, subject_id=SUBJECT)

            mine = await store.latest_topic(user_id=USER, subject_id=SUBJECT)
            theirs = await store.latest_topic(user_id=other_user, subject_id=SUBJECT)
            opportunities = await store.list_follow_up_opportunities(subject_id=SUBJECT, now=now)

    assert mine is None
    assert theirs is not None
    assert {item.topic for item in opportunities} == {"series"}


async def test_old_facts_fall_outside_opportunity_lookback() -> None:
    now = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)

    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'ltm.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyLtmStore(session)
            await store.record_fact(
                _fact(topic="viejo", closed_at=datetime(2026, 6, 1, 10, 0, tzinfo=UTC))
            )
            opportunities = await store.list_follow_up_opportunities(subject_id=SUBJECT, now=now)

    assert opportunities == ()
