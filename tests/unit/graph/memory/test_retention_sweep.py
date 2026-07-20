"""Behavior tests for the global session retention sweep."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.models import (
    ConfigUpdateDraftId,
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.domain.turn import StmSnapshot
from discord_bot.graph.memory.a6_draft_index import A6DraftIndex
from discord_bot.graph.memory.dm_binding import StoreDmSubjectBinding
from discord_bot.graph.memory.retention_sweep import RetentionSweep
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
from discord_bot.graph.memory.session_memory import (
    SessionMemory,
    SessionPointer,
    session_thread_id,
)
from tests.unit.graph.memory._helpers import write_stm_checkpoint

NOW = datetime(2026, 7, 16, 12, 0, tzinfo=UTC)
USER = UserId("student-1")
SUBJECT = SubjectId("algebra")
TOKEN = "session-1"


def _sweep(
    memory: SessionMemory,
    *,
    a6_draft_index: A6DraftIndex | None = None,
    saver: BaseCheckpointSaver[Any] | None = None,
) -> RetentionSweep:
    return RetentionSweep(
        session_memory=memory,
        session_lifecycle=SessionLifecycle(session_memory=memory, now=lambda: NOW),
        a6_draft_index=a6_draft_index,
        saver=saver,
        now=lambda: NOW,
    )


class OneThreadDeleteFails(InMemorySaver):
    async def adelete_thread(self, thread_id: str) -> None:
        if thread_id == session_thread_id(USER, SUBJECT, TOKEN):
            raise RuntimeError("checkpoint unavailable")
        await super().adelete_thread(thread_id)


class FirstPointerDeleteFails(InMemoryStore):
    def __init__(self) -> None:
        super().__init__()
        self.failed_once = False

    async def adelete(self, namespace: tuple[str, ...], key: str) -> None:
        if namespace[0] == "session" and not self.failed_once:
            self.failed_once = True
            raise RuntimeError("pointer delete unavailable")
        await super().adelete(namespace, key)


async def test_expired_session_is_closed_into_ltm() -> None:
    store = InMemoryStore()
    saver = InMemorySaver()
    memory = SessionMemory(store=store, saver=saver)
    pointer = SessionPointer(
        session_token=TOKEN,
        last_turn_at=NOW - timedelta(minutes=31),
        active_intent="límites",
        origin_visibility=OriginVisibility.PUBLIC,
    )
    await memory.put_pointer(user_id=USER, subject_id=SUBJECT, pointer=pointer)
    await write_stm_checkpoint(
        saver,
        user_id=USER,
        subject_id=SUBJECT,
        session_token=TOKEN,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="límites",
            last_turn_at=pointer.last_turn_at,
            confidence=None,
            active_specialist=None,
            origin_visibility=OriginVisibility.PUBLIC,
            active_intent_origin_visibility=OriginVisibility.PUBLIC,
        ),
    )
    sweep = _sweep(memory)

    closed = await sweep.run_sweep()

    assert closed == 1
    assert await memory.get_pointer(user_id=USER, subject_id=SUBJECT) is None
    assert await memory.read_stm(user_id=USER, subject_id=SUBJECT, session_token=TOKEN) is None
    assert (
        await memory.latest_topic(
            user_id=USER,
            subject_id=SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "límites"
    )


async def test_recent_checkpoint_prevents_close_from_stale_pointer() -> None:
    store = InMemoryStore()
    saver = InMemorySaver()
    memory = SessionMemory(store=store, saver=saver)
    stale_pointer = SessionPointer(
        session_token=TOKEN,
        last_turn_at=NOW - timedelta(minutes=31),
        active_intent="tema viejo",
        origin_visibility=OriginVisibility.PUBLIC,
    )
    await memory.put_pointer(user_id=USER, subject_id=SUBJECT, pointer=stale_pointer)
    await write_stm_checkpoint(
        saver,
        user_id=USER,
        subject_id=SUBJECT,
        session_token=TOKEN,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="tema vigente",
            last_turn_at=NOW - timedelta(minutes=10),
            confidence=None,
            active_specialist=None,
            origin_visibility=OriginVisibility.PUBLIC,
            active_intent_origin_visibility=OriginVisibility.PUBLIC,
        ),
    )
    sweep = _sweep(memory)

    closed = await sweep.run_sweep()

    assert closed == 0
    assert await memory.get_pointer(user_id=USER, subject_id=SUBJECT) == stale_pointer
    assert (
        await memory.latest_topic(
            user_id=USER,
            subject_id=SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        is None
    )


async def test_one_pointer_failure_does_not_stop_other_subjects() -> None:
    store = InMemoryStore()
    saver = OneThreadDeleteFails()
    memory = SessionMemory(store=store, saver=saver)
    failing_pointer = SessionPointer(
        session_token=TOKEN,
        last_turn_at=NOW - timedelta(hours=2),
        active_intent="límites",
        origin_visibility=OriginVisibility.PUBLIC,
    )
    healthy_user = UserId("student-2")
    healthy_subject = SubjectId("geometry")
    healthy_pointer = SessionPointer(
        session_token="session-2",
        last_turn_at=NOW - timedelta(hours=2),
        active_intent="triángulos",
        origin_visibility=OriginVisibility.DM,
    )
    await memory.put_pointer(user_id=USER, subject_id=SUBJECT, pointer=failing_pointer)
    await memory.put_pointer(
        user_id=healthy_user,
        subject_id=healthy_subject,
        pointer=healthy_pointer,
    )
    sweep = _sweep(memory)

    closed = await sweep.run_sweep()

    assert closed == 1
    assert await memory.get_pointer(user_id=USER, subject_id=SUBJECT) == failing_pointer
    assert await memory.get_pointer(user_id=healthy_user, subject_id=healthy_subject) is None


async def test_expired_checkpoint_values_override_stale_pointer_on_close() -> None:
    store = InMemoryStore()
    saver = InMemorySaver()
    memory = SessionMemory(store=store, saver=saver)
    pointer = SessionPointer(
        session_token=TOKEN,
        last_turn_at=NOW - timedelta(hours=2),
        active_intent="tema viejo",
        origin_visibility=OriginVisibility.PUBLIC,
    )
    await memory.put_pointer(user_id=USER, subject_id=SUBJECT, pointer=pointer)
    await write_stm_checkpoint(
        saver,
        user_id=USER,
        subject_id=SUBJECT,
        session_token=TOKEN,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="tema autoritativo",
            last_turn_at=NOW - timedelta(minutes=45),
            confidence=None,
            active_specialist=None,
            origin_visibility=OriginVisibility.DM,
            active_intent_origin_visibility=OriginVisibility.DM,
        ),
    )
    sweep = _sweep(memory)

    assert await sweep.run_sweep() == 1
    assert (
        await memory.latest_topic(
            user_id=USER,
            subject_id=SUBJECT,
            target_visibility=OriginVisibility.DM,
        )
        == "tema autoritativo"
    )


async def test_dm_subject_bindings_are_not_swept() -> None:
    store = InMemoryStore()
    memory = SessionMemory(store=store, saver=InMemorySaver())
    binding = StoreDmSubjectBinding(
        store=store,
        now=lambda: NOW,
        ttl=timedelta(hours=1),
    )
    await binding.bind(user_id=USER, subject_id=SUBJECT)
    sweep = _sweep(memory)

    assert await sweep.run_sweep() == 0
    assert await binding.bound_subject(user_id=USER) == SUBJECT


async def test_pointer_delete_retry_keeps_one_stable_close_fact() -> None:
    store = FirstPointerDeleteFails()
    saver = InMemorySaver()
    memory = SessionMemory(store=store, saver=saver)
    stale_pointer = SessionPointer(
        session_token=TOKEN,
        last_turn_at=NOW - timedelta(hours=2),
        active_intent="tema viejo",
        origin_visibility=OriginVisibility.PUBLIC,
    )
    authoritative_close_at = NOW - timedelta(minutes=45)
    await memory.put_pointer(user_id=USER, subject_id=SUBJECT, pointer=stale_pointer)
    await write_stm_checkpoint(
        saver,
        user_id=USER,
        subject_id=SUBJECT,
        session_token=TOKEN,
        snapshot=StmSnapshot(
            subject_id=SUBJECT,
            active_intent="tema autoritativo",
            last_turn_at=authoritative_close_at,
            confidence=None,
            active_specialist=None,
            origin_visibility=OriginVisibility.DM,
            active_intent_origin_visibility=OriginVisibility.DM,
        ),
    )
    sweep = _sweep(memory)

    assert await sweep.run_sweep() == 0
    assert await sweep.run_sweep() == 1

    facts = await store.asearch(("ltm", str(SUBJECT), str(USER)))
    assert len(facts) == 1
    assert facts[0].value["session_closed_at"] == authoritative_close_at.isoformat()
    assert facts[0].value["topic"] == "tema autoritativo"


async def test_expired_a6_drafts_are_swept_without_ltm_facts() -> None:
    store = InMemoryStore()
    saver = InMemorySaver()
    memory = SessionMemory(store=store, saver=saver)
    drafts = A6DraftIndex(store)
    expired = ConfigUpdateDraftId("expired")
    recent = ConfigUpdateDraftId("recent")
    await drafts.put(
        subject_id=SUBJECT,
        draft_id=expired,
        created_at=NOW - timedelta(hours=24, seconds=1),
    )
    await drafts.put(
        subject_id=SUBJECT,
        draft_id=recent,
        created_at=NOW - timedelta(hours=23),
    )
    sweep = _sweep(
        memory,
        a6_draft_index=drafts,
        saver=saver,
    )

    assert await sweep.run_sweep() == 1
    assert await drafts.get(subject_id=SUBJECT, draft_id=expired) is None
    assert await drafts.get(subject_id=SUBJECT, draft_id=recent) is not None
    assert await store.asearch(("ltm",)) == []
