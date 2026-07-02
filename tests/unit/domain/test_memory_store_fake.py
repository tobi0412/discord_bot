"""Behavior tests for in-memory port fakes."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.domain.models import (
    ChannelMetadata,
    OriginVisibility,
    ParticipantRole,
    StmSnapshot,
    SubjectId,
    TurnContext,
    UserId,
)
from tests.fakes.memory_store import FakeMemoryStore


async def test_fake_memory_store_partitions_by_user_and_subject(
    memory_store: FakeMemoryStore,
) -> None:
    algebra = SubjectId("algebra")
    calculus = SubjectId("calculus")
    alice = UserId("alice")
    bob = UserId("bob")
    snapshot = StmSnapshot(
        subject_id=algebra,
        active_intent="theory",
        last_turn_at=datetime(2026, 6, 30, 9, 0, tzinfo=UTC),
        confidence=0.8,
    )

    await memory_store.save_stm(user_id=alice, subject_id=algebra, snapshot=snapshot)

    assert await memory_store.load_stm(user_id=alice, subject_id=algebra) == snapshot
    assert await memory_store.load_stm(user_id=alice, subject_id=calculus) is None
    assert await memory_store.load_stm(user_id=bob, subject_id=algebra) is None


async def test_turn_context_can_carry_stm_loaded_from_fake(memory_store: FakeMemoryStore) -> None:
    subject_id = SubjectId("physics")
    user_id = UserId("student-7")
    snapshot = StmSnapshot(
        subject_id=subject_id,
        active_intent="quiz",
        last_turn_at=None,
        confidence=None,
    )
    await memory_store.save_stm(user_id=user_id, subject_id=subject_id, snapshot=snapshot)

    context = TurnContext(
        subject_id=subject_id,
        user_id=user_id,
        message="Can we do a quick quiz?",
        origin_visibility=OriginVisibility.DM,
        role=ParticipantRole.STUDENT,
        channel=ChannelMetadata(
            discord_surface=None,
            channel_id=None,
            guild_id=None,
        ),
        validated_code=None,
        stm=await memory_store.load_stm(user_id=user_id, subject_id=subject_id),
    )

    assert context.stm == snapshot
