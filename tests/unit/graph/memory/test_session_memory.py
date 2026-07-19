"""Unit tests for SessionMemory (pointer + LTM + close/clear + STM read)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.models import (
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.domain.turn import (
    ActiveSpecialist,
    StmSnapshot,
)
from discord_bot.graph.memory.session_memory import (
    SessionMemory,
    SessionPointer,
    session_thread_id,
)
from tests.unit.graph.memory._helpers import write_stm_checkpoint

_USER = UserId("u1")
_SUBJECT = SubjectId("algebra")
_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)


def _memory() -> SessionMemory:
    return SessionMemory(store=InMemoryStore(), saver=InMemorySaver())


def _pointer(**over: Any) -> SessionPointer:
    fields: dict[str, Any] = {
        "session_token": "t-1",
        "last_turn_at": _NOW,
        "active_intent": "límites",
        "origin_visibility": OriginVisibility.PUBLIC,
    }
    fields.update(over)
    return SessionPointer(**fields)


def test_session_thread_id_format() -> None:
    assert session_thread_id(_USER, _SUBJECT, "tok") == "u1:algebra:tok"


async def test_pointer_round_trip_preserves_types() -> None:
    mem = _memory()
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=_pointer())
    got = await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT)
    assert got == _pointer()
    assert got is not None
    assert isinstance(got.origin_visibility, OriginVisibility)
    assert isinstance(got.last_turn_at, datetime)


async def test_get_pointer_absent_returns_none() -> None:
    assert await _memory().get_pointer(user_id=_USER, subject_id=_SUBJECT) is None


async def test_delete_pointer() -> None:
    mem = _memory()
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=_pointer())
    await mem.delete_pointer(user_id=_USER, subject_id=_SUBJECT)
    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) is None


async def test_latest_topic_returns_newest() -> None:
    mem = _memory()
    await mem.record_close_fact(
        user_id=_USER,
        subject_id=_SUBJECT,
        topic="viejo",
        session_closed_at=_NOW - timedelta(days=2),
        origin_visibility=OriginVisibility.PUBLIC,
    )
    await mem.record_close_fact(
        user_id=_USER,
        subject_id=_SUBJECT,
        topic="nuevo",
        session_closed_at=_NOW,
        origin_visibility=OriginVisibility.DM,
    )
    assert (
        await mem.latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "nuevo"
    )


async def test_latest_topic_none_when_empty() -> None:
    assert (
        await _memory().latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        is None
    )


async def test_clear_ltm_only_touches_that_partition() -> None:
    mem = _memory()
    other = UserId("u2")
    for user, topic in ((_USER, "mine"), (other, "theirs")):
        await mem.record_close_fact(
            user_id=user,
            subject_id=_SUBJECT,
            topic=topic,
            session_closed_at=_NOW,
            origin_visibility=OriginVisibility.PUBLIC,
        )
    await mem.clear_ltm(user_id=_USER, subject_id=_SUBJECT)
    assert (
        await mem.latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        is None
    )
    assert (
        await mem.latest_topic(
            user_id=other,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "theirs"
    )


async def test_clear_ltm_for_reserved_named_subject_leaves_pointers_intact() -> None:
    # A subject that slugifies to a reserved root ("session") must not let the LTM
    # namespace prefix-match and delete another subject's session pointer (ADR §5).
    mem = _memory()
    await mem.put_pointer(user_id=_USER, subject_id=SubjectId("math"), pointer=_pointer())
    await mem.clear_ltm(user_id=_USER, subject_id=SubjectId("session"))
    assert await mem.get_pointer(user_id=_USER, subject_id=SubjectId("math")) is not None


async def test_close_session_writes_fact_then_deletes_pointer() -> None:
    mem = _memory()
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=_pointer())
    await mem.close_session(user_id=_USER, subject_id=_SUBJECT, pointer=_pointer())
    assert (
        await mem.latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "límites"
    )
    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) is None


async def test_close_session_topic_conditional_no_fact_without_intent() -> None:
    mem = _memory()
    pointer = _pointer(active_intent=None)
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    await mem.close_session(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    assert (
        await mem.latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        is None
    )
    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) is None


async def test_close_session_is_idempotent() -> None:
    mem = _memory()
    pointer = _pointer()
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    await mem.close_session(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    await mem.close_session(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    assert (
        await mem.latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "límites"
    )


async def test_close_session_aborts_all_deletes_when_fact_write_fails() -> None:
    class _LtmWriteFails(InMemoryStore):
        async def aput(self, namespace: tuple[str, ...], key: str, value: Any, **kw: Any) -> None:
            if namespace[0] not in ("session", "dm_binding"):
                raise RuntimeError("ltm write down")
            await super().aput(namespace, key, value, **kw)

    store = _LtmWriteFails()
    saver = InMemorySaver()
    mem = SessionMemory(store=store, saver=saver)
    pointer = _pointer()
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    snapshot = StmSnapshot(
        subject_id=_SUBJECT,
        active_intent="límites",
        last_turn_at=_NOW,
        confidence=None,
        active_specialist=None,
        origin_visibility=OriginVisibility.PUBLIC,
        active_intent_origin_visibility=OriginVisibility.PUBLIC,
    )
    await write_stm_checkpoint(
        saver,
        user_id=_USER,
        subject_id=_SUBJECT,
        session_token=pointer.session_token,
        snapshot=snapshot,
    )
    try:
        await mem.close_session(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    except RuntimeError:
        pass
    else:  # pragma: no cover - the fact write must raise
        raise AssertionError("expected the failing fact write to propagate")
    # pointer deleted last = retry marker: it must survive when the fact write fails
    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) == pointer
    assert (
        await mem.read_stm(
            user_id=_USER,
            subject_id=_SUBJECT,
            session_token=pointer.session_token,
        )
        == snapshot
    )


async def test_close_session_keeps_pointer_when_checkpoint_delete_fails() -> None:
    class _CheckpointDeleteFails(InMemorySaver):
        async def adelete_thread(self, thread_id: str) -> None:
            raise RuntimeError(f"cannot delete {thread_id}")

    mem = SessionMemory(store=InMemoryStore(), saver=_CheckpointDeleteFails())
    pointer = _pointer()
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)

    try:
        await mem.close_session(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    except RuntimeError:
        pass
    else:  # pragma: no cover - checkpoint deletion must raise
        raise AssertionError("expected checkpoint deletion to fail")

    assert (
        await mem.latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "límites"
    )
    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) == pointer


async def test_clear_session_wipes_without_writing_a_fact() -> None:
    mem = _memory()
    pointer = _pointer()
    await mem.put_pointer(user_id=_USER, subject_id=_SUBJECT, pointer=pointer)
    await mem.record_close_fact(
        user_id=_USER,
        subject_id=_SUBJECT,
        topic="old",
        session_closed_at=_NOW - timedelta(days=1),
        origin_visibility=OriginVisibility.PUBLIC,
    )
    await mem.clear_session(user_id=_USER, subject_id=_SUBJECT)
    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) is None
    assert (
        await mem.latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        is None
    )


async def test_read_stm_returns_deserialized_snapshot() -> None:
    saver = InMemorySaver()
    mem = SessionMemory(store=InMemoryStore(), saver=saver)
    snapshot = StmSnapshot(
        subject_id=_SUBJECT,
        active_intent="límites",
        last_turn_at=_NOW,
        confidence=0.9,
        active_specialist=ActiveSpecialist.TUTOR,
    )
    await write_stm_checkpoint(
        saver, user_id=_USER, subject_id=_SUBJECT, session_token="t-1", snapshot=snapshot
    )
    got = await mem.read_stm(user_id=_USER, subject_id=_SUBJECT, session_token="t-1")
    assert got == snapshot
    assert got is not None
    assert isinstance(got.active_specialist, ActiveSpecialist)


async def test_read_stm_none_when_thread_absent() -> None:
    mem = _memory()
    assert await mem.read_stm(user_id=_USER, subject_id=_SUBJECT, session_token="missing") is None
