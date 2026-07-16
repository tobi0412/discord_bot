"""Unit tests for the Store-backed FollowUpOpportunitySource (A4 bridge)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.models import OriginVisibility, SubjectId, UserId
from discord_bot.graph.memory.opportunity_source import StoreFollowUpOpportunitySource
from discord_bot.graph.memory.session_memory import SessionMemory

_SUBJECT = SubjectId("algebra")
_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)


async def _seed(
    store: BaseStore, *, user: UserId, subject: SubjectId, topic: str, closed: datetime
) -> None:
    mem = SessionMemory(store=store, saver=InMemorySaver())
    await mem.record_close_fact(
        user_id=user,
        subject_id=subject,
        topic=topic,
        session_closed_at=closed,
        origin_visibility=OriginVisibility.PUBLIC,
    )


async def test_lists_recent_opportunities_across_users() -> None:
    store = InMemoryStore()
    await _seed(
        store, user=UserId("u1"), subject=_SUBJECT, topic="t1", closed=_NOW - timedelta(days=3)
    )
    await _seed(
        store, user=UserId("u2"), subject=_SUBJECT, topic="t2", closed=_NOW - timedelta(days=1)
    )
    source = StoreFollowUpOpportunitySource(store=store)

    opportunities = await source.list_follow_up_opportunities(subject_id=_SUBJECT, now=_NOW)

    by_user = {o.user_id: o for o in opportunities}
    assert set(by_user) == {UserId("u1"), UserId("u2")}
    assert by_user[UserId("u1")].topic == "t1"
    assert by_user[UserId("u1")].session_closed_at == _NOW - timedelta(days=3)


async def test_excludes_facts_older_than_six_days() -> None:
    store = InMemoryStore()
    await _seed(
        store, user=UserId("u1"), subject=_SUBJECT, topic="stale", closed=_NOW - timedelta(days=7)
    )
    await _seed(
        store, user=UserId("u2"), subject=_SUBJECT, topic="fresh", closed=_NOW - timedelta(days=2)
    )
    source = StoreFollowUpOpportunitySource(store=store)

    opportunities = await source.list_follow_up_opportunities(subject_id=_SUBJECT, now=_NOW)

    assert [o.topic for o in opportunities] == ["fresh"]


async def test_isolated_by_subject() -> None:
    store = InMemoryStore()
    await _seed(
        store, user=UserId("u1"), subject=_SUBJECT, topic="mine", closed=_NOW - timedelta(days=1)
    )
    await _seed(
        store,
        user=UserId("u1"),
        subject=SubjectId("fisica"),
        topic="other",
        closed=_NOW - timedelta(days=1),
    )
    source = StoreFollowUpOpportunitySource(store=store)

    opportunities = await source.list_follow_up_opportunities(subject_id=_SUBJECT, now=_NOW)

    assert [o.topic for o in opportunities] == ["mine"]


async def test_empty_when_no_facts() -> None:
    source = StoreFollowUpOpportunitySource(store=InMemoryStore())
    assert await source.list_follow_up_opportunities(subject_id=_SUBJECT, now=_NOW) == ()
