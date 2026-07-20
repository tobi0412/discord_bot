"""Unit tests for CheckpointerStudentMemoryAdmin (/mi-historial, /borrar-historial)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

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
from discord_bot.graph.memory.memory_admin import CheckpointerStudentMemoryAdmin
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
from discord_bot.graph.memory.session_memory import SessionMemory, SessionPointer
from tests.fakes.dm_subject_binding import FakeDmSubjectBinding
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


def _admin(
    mem: SessionMemory, binding: FakeDmSubjectBinding, clock: list[datetime]
) -> CheckpointerStudentMemoryAdmin:
    return CheckpointerStudentMemoryAdmin(
        session_memory=mem,
        session_lifecycle=SessionLifecycle(session_memory=mem, now=lambda: clock[0]),
        dm_binding=binding,
    )


async def test_summary_returns_active_snapshot() -> None:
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
    admin = _admin(mem, FakeDmSubjectBinding(), [_NOW + timedelta(minutes=5)])
    assert await admin.summary(user_id=_USER, subject_id=_SUBJECT) == _SNAP


async def test_summary_none_when_no_pointer() -> None:
    mem = SessionMemory(store=InMemoryStore(), saver=InMemorySaver())
    admin = _admin(mem, FakeDmSubjectBinding(), [_NOW])
    assert await admin.summary(user_id=_USER, subject_id=_SUBJECT) is None


async def test_summary_none_when_session_expired() -> None:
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
    admin = _admin(mem, FakeDmSubjectBinding(), [_NOW + timedelta(minutes=45)])
    assert await admin.summary(user_id=_USER, subject_id=_SUBJECT) is None


async def test_summary_reconciles_stale_pointer_against_checkpoint() -> None:
    # Regression: the pointer mirror is stale (its last_turn_at would read as
    # expired), but the checkpoint STM shows recent activity. summary must
    # reconcile like the runner/sweep and return the snapshot, not "no memory".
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
    admin = _admin(mem, FakeDmSubjectBinding(), [_NOW])
    assert await admin.summary(user_id=_USER, subject_id=_SUBJECT) == recent


async def test_clear_wipes_partition_and_matching_binding() -> None:
    store, saver = InMemoryStore(), InMemorySaver()
    mem = SessionMemory(store=store, saver=saver)
    await mem.put_pointer(
        user_id=_USER,
        subject_id=_SUBJECT,
        pointer=SessionPointer("t-1", _NOW, "x", OriginVisibility.PUBLIC),
    )
    await mem.record_close_fact(
        user_id=_USER,
        subject_id=_SUBJECT,
        topic="x",
        session_closed_at=_NOW,
        origin_visibility=OriginVisibility.PUBLIC,
    )
    binding = FakeDmSubjectBinding()
    await binding.bind(user_id=_USER, subject_id=_SUBJECT)
    admin = _admin(mem, binding, [_NOW])

    await admin.clear(user_id=_USER, subject_id=_SUBJECT)

    assert await mem.get_pointer(user_id=_USER, subject_id=_SUBJECT) is None
    assert (
        await mem.latest_topic(
            user_id=_USER,
            subject_id=_SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        is None
    )
    assert await binding.bound_subject(user_id=_USER) is None


async def test_clear_keeps_binding_bound_to_a_different_subject() -> None:
    mem = SessionMemory(store=InMemoryStore(), saver=InMemorySaver())
    binding = FakeDmSubjectBinding()
    await binding.bind(user_id=_USER, subject_id=SubjectId("fisica"))
    admin = _admin(mem, binding, [_NOW])

    await admin.clear(user_id=_USER, subject_id=_SUBJECT)

    assert await binding.bound_subject(user_id=_USER) == SubjectId("fisica")
