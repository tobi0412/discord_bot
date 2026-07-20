"""Behavior tests for SessionLifecycle (inspect + close_if_expired)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.models import OriginVisibility, SubjectId, UserId
from discord_bot.domain.session_resolver import SessionOpen, SessionPointer, SessionReuse
from discord_bot.domain.turn import ActiveSpecialist, StmSnapshot
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
from discord_bot.graph.memory.session_memory import SessionMemory
from tests.unit.graph.memory._helpers import write_stm_checkpoint

_USER = UserId("u1")
_SUBJECT = SubjectId("algebra")
_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)

_SNAP = StmSnapshot(
    subject_id=_SUBJECT,
    active_intent="límites",
    last_turn_at=_NOW,
    confidence=None,
    active_specialist=ActiveSpecialist.TUTOR,
)


def _lifecycle(mem: SessionMemory, clock: list[datetime]) -> SessionLifecycle:
    return SessionLifecycle(session_memory=mem, now=lambda: clock[0])


async def test_inspect_reuses_active_session() -> None:
    store, saver = InMemoryStore(), InMemorySaver()
    mem = SessionMemory(store=store, saver=saver)
    pointer = SessionPointer("t-1", _NOW, "límites", OriginVisibility.PUBLIC)
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    await write_stm_checkpoint(
        saver, user_id=_USER, subject_id=_SUBJECT, session_token="t-1", snapshot=_SNAP
    )
    lifecycle = _lifecycle(mem, [_NOW + timedelta(minutes=5)])

    view = await lifecycle.inspect(user_id=_USER, subject_id=_SUBJECT)

    assert isinstance(view.decision, SessionReuse)
    assert view.decision.session_token == "t-1"
    assert view.checkpoint_stm == _SNAP
    assert view.effective_pointer is not None


async def test_inspect_opens_when_expired() -> None:
    store, saver = InMemoryStore(), InMemorySaver()
    mem = SessionMemory(store=store, saver=saver)
    await mem.put_pointer(
        user_id=_USER,
        subject_id=_SUBJECT,
        pointer=SessionPointer("t-1", _NOW, "límites", OriginVisibility.PUBLIC),
    )
    await write_stm_checkpoint(
        saver, user_id=_USER, subject_id=_SUBJECT, session_token="t-1", snapshot=_SNAP
    )
    lifecycle = _lifecycle(mem, [_NOW + timedelta(minutes=45)])

    view = await lifecycle.inspect(user_id=_USER, subject_id=_SUBJECT)

    assert isinstance(view.decision, SessionOpen)
    assert view.effective_pointer is not None
    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) is not None


async def test_inspect_reconciles_stale_pointer_against_checkpoint() -> None:
    store, saver = InMemoryStore(), InMemorySaver()
    mem = SessionMemory(store=store, saver=saver)
    await mem.put_pointer(
        user_id=_USER,
        subject_id=_SUBJECT,
        pointer=SessionPointer(
            "t-1", _NOW - timedelta(minutes=45), "límites", OriginVisibility.PUBLIC
        ),
    )
    recent = StmSnapshot(
        subject_id=_SUBJECT,
        active_intent="límites",
        last_turn_at=_NOW - timedelta(minutes=5),
        confidence=None,
        active_specialist=ActiveSpecialist.TUTOR,
    )
    await write_stm_checkpoint(
        saver, user_id=_USER, subject_id=_SUBJECT, session_token="t-1", snapshot=recent
    )
    lifecycle = _lifecycle(mem, [_NOW])

    view = await lifecycle.inspect(user_id=_USER, subject_id=_SUBJECT)

    assert isinstance(view.decision, SessionReuse)
    assert view.checkpoint_stm == recent
    assert view.effective_pointer is not None
    assert view.effective_pointer.last_turn_at == recent.last_turn_at


async def test_close_if_expired_closes_and_returns_true() -> None:
    store, saver = InMemoryStore(), InMemorySaver()
    mem = SessionMemory(store=store, saver=saver)
    await mem.put_pointer(
        user_id=_USER,
        subject_id=_SUBJECT,
        pointer=SessionPointer("t-1", _NOW, "límites", OriginVisibility.PUBLIC),
    )
    await write_stm_checkpoint(
        saver, user_id=_USER, subject_id=_SUBJECT, session_token="t-1", snapshot=_SNAP
    )
    lifecycle = _lifecycle(mem, [_NOW + timedelta(minutes=45)])

    closed = await lifecycle.close_if_expired(user_id=_USER, subject_id=_SUBJECT)

    assert closed is True
    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) is None
    assert (
        await mem.latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "límites"
    )


async def test_close_if_expired_with_reuse_view_is_noop() -> None:
    store, saver = InMemoryStore(), InMemorySaver()
    mem = SessionMemory(store=store, saver=saver)
    pointer = SessionPointer("t-1", _NOW, "límites", OriginVisibility.PUBLIC)
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    await write_stm_checkpoint(
        saver, user_id=_USER, subject_id=_SUBJECT, session_token="t-1", snapshot=_SNAP
    )
    lifecycle = _lifecycle(mem, [_NOW + timedelta(minutes=5)])
    view = await lifecycle.inspect(user_id=_USER, subject_id=_SUBJECT)

    closed = await lifecycle.close_if_expired(user_id=_USER, subject_id=_SUBJECT, view=view)

    assert closed is False
    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) == pointer


async def test_close_if_expired_no_pointer_returns_false() -> None:
    mem = SessionMemory(store=InMemoryStore(), saver=InMemorySaver())
    lifecycle = _lifecycle(mem, [_NOW])

    assert await lifecycle.close_if_expired(user_id=_USER, subject_id=_SUBJECT) is False
