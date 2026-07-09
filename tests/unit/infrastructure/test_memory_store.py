"""Behavior tests for the runtime MemoryStore implementation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from discord_bot.domain.models import ActiveSpecialist, StmSnapshot, SubjectId, UserId
from discord_bot.infrastructure.memory_store import InProcessMemoryStore


def _snapshot(
    *,
    subject_id: SubjectId,
    last_turn_at: datetime | None,
    active_intent: str = "theory",
    active_specialist: ActiveSpecialist | None = ActiveSpecialist.TUTOR,
) -> StmSnapshot:
    return StmSnapshot(
        subject_id=subject_id,
        active_intent=active_intent,
        last_turn_at=last_turn_at,
        confidence=0.8,
        active_specialist=active_specialist,
    )


async def test_in_process_memory_store_partitions_stm_by_user_and_subject() -> None:
    now = datetime(2026, 7, 3, 12, 0, tzinfo=UTC)
    store = InProcessMemoryStore(now=lambda: now)
    algebra = SubjectId("algebra")
    calculus = SubjectId("calculus")
    alice = UserId("alice")
    bob = UserId("bob")
    snapshot = _snapshot(subject_id=algebra, last_turn_at=now)

    await store.save_stm(user_id=alice, subject_id=algebra, snapshot=snapshot)

    assert await store.load_stm(user_id=alice, subject_id=algebra) == snapshot
    assert await store.load_stm(user_id=alice, subject_id=calculus) is None
    assert await store.load_stm(user_id=bob, subject_id=algebra) is None


async def test_in_process_memory_store_discards_snapshot_at_timeout_boundary() -> None:
    loaded_at = datetime(2026, 7, 3, 12, 30, tzinfo=UTC)
    subject_id = SubjectId("algebra")
    user_id = UserId("alice")
    store = InProcessMemoryStore(
        session_inactivity_timeout=timedelta(minutes=30),
        now=lambda: loaded_at,
    )
    snapshot = _snapshot(
        subject_id=subject_id,
        last_turn_at=datetime(2026, 7, 3, 12, 0, tzinfo=UTC),
    )

    await store.save_stm(user_id=user_id, subject_id=subject_id, snapshot=snapshot)

    assert await store.load_stm(user_id=user_id, subject_id=subject_id) is None


async def test_in_process_memory_store_does_not_resurrect_discarded_snapshot() -> None:
    current_time = datetime(2026, 7, 3, 12, 31, tzinfo=UTC)
    subject_id = SubjectId("algebra")
    user_id = UserId("alice")
    store = InProcessMemoryStore(
        session_inactivity_timeout=timedelta(minutes=30),
        now=lambda: current_time,
    )
    snapshot = _snapshot(
        subject_id=subject_id,
        last_turn_at=datetime(2026, 7, 3, 12, 0, tzinfo=UTC),
    )

    await store.save_stm(user_id=user_id, subject_id=subject_id, snapshot=snapshot)

    assert await store.load_stm(user_id=user_id, subject_id=subject_id) is None
    current_time = datetime(2026, 7, 3, 12, 1, tzinfo=UTC)
    assert await store.load_stm(user_id=user_id, subject_id=subject_id) is None


async def test_in_process_memory_store_loads_fresh_snapshot_inside_timeout() -> None:
    loaded_at = datetime(2026, 7, 3, 12, 29, 59, tzinfo=UTC)
    subject_id = SubjectId("algebra")
    user_id = UserId("alice")
    store = InProcessMemoryStore(
        session_inactivity_timeout=timedelta(minutes=30),
        now=lambda: loaded_at,
    )
    snapshot = _snapshot(
        subject_id=subject_id,
        last_turn_at=datetime(2026, 7, 3, 12, 0, tzinfo=UTC),
    )

    await store.save_stm(user_id=user_id, subject_id=subject_id, snapshot=snapshot)

    assert await store.load_stm(user_id=user_id, subject_id=subject_id) == snapshot


async def test_in_process_memory_store_loads_snapshot_without_last_turn_at() -> None:
    subject_id = SubjectId("algebra")
    user_id = UserId("alice")
    store = InProcessMemoryStore(
        session_inactivity_timeout=timedelta(minutes=30),
        now=lambda: datetime(2026, 7, 3, 12, 30, tzinfo=UTC),
    )
    snapshot = _snapshot(subject_id=subject_id, last_turn_at=None)

    await store.save_stm(user_id=user_id, subject_id=subject_id, snapshot=snapshot)

    assert await store.load_stm(user_id=user_id, subject_id=subject_id) == snapshot


async def test_in_process_memory_store_overwrites_saved_snapshot() -> None:
    now = datetime(2026, 7, 3, 12, 0, tzinfo=UTC)
    subject_id = SubjectId("algebra")
    user_id = UserId("alice")
    store = InProcessMemoryStore(now=lambda: now)
    first = _snapshot(
        subject_id=subject_id,
        last_turn_at=now,
        active_intent="theory",
        active_specialist=ActiveSpecialist.TUTOR,
    )
    second = _snapshot(
        subject_id=subject_id,
        last_turn_at=now,
        active_intent="admin",
        active_specialist=ActiveSpecialist.ADMIN,
    )

    await store.save_stm(user_id=user_id, subject_id=subject_id, snapshot=first)
    await store.save_stm(user_id=user_id, subject_id=subject_id, snapshot=second)

    assert await store.load_stm(user_id=user_id, subject_id=subject_id) == second


async def test_in_process_memory_store_loads_freshest_open_bound_subject() -> None:
    now = datetime(2026, 7, 3, 12, 0, tzinfo=UTC)
    user_id = UserId("alice")
    algebra = SubjectId("algebra")
    calculus = SubjectId("calculus")
    expired = SubjectId("expired")
    store = InProcessMemoryStore(
        session_inactivity_timeout=timedelta(minutes=30),
        now=lambda: now,
    )

    await store.save_stm(
        user_id=user_id,
        subject_id=expired,
        snapshot=_snapshot(
            subject_id=expired,
            last_turn_at=datetime(2026, 7, 3, 11, 0, tzinfo=UTC),
        ),
    )
    await store.save_stm(
        user_id=user_id,
        subject_id=algebra,
        snapshot=_snapshot(
            subject_id=algebra,
            last_turn_at=datetime(2026, 7, 3, 11, 45, tzinfo=UTC),
        ),
    )
    await store.save_stm(
        user_id=user_id,
        subject_id=calculus,
        snapshot=_snapshot(
            subject_id=calculus,
            last_turn_at=datetime(2026, 7, 3, 11, 55, tzinfo=UTC),
        ),
    )

    assert await store.load_bound_subject_id(user_id=user_id) == calculus


async def test_expired_session_with_topic_records_ltm_fact() -> None:
    from datetime import UTC, datetime, timedelta

    from discord_bot.domain.models import StmSnapshot, SubjectId, UserId
    from discord_bot.infrastructure.memory_store import InProcessMemoryStore
    from tests.fakes.ltm_store import FakeLtmStore

    closed_at = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)
    ltm = FakeLtmStore()
    store = InProcessMemoryStore(
        ltm_store=ltm,
        now=lambda: closed_at + timedelta(hours=2),
    )
    await store.save_stm(
        user_id=UserId("student-1"),
        subject_id=SubjectId("algebra"),
        snapshot=StmSnapshot(
            subject_id=SubjectId("algebra"),
            active_intent="límites laterales",
            last_turn_at=closed_at,
            confidence=0.9,
            active_specialist=None,
        ),
    )

    loaded = await store.load_stm(user_id=UserId("student-1"), subject_id=SubjectId("algebra"))

    assert loaded is None
    assert len(ltm.facts) == 1
    fact = ltm.facts[0]
    assert fact.topic == "límites laterales"
    assert fact.session_closed_at == closed_at


async def test_expired_session_without_topic_records_nothing() -> None:
    from datetime import UTC, datetime, timedelta

    from discord_bot.domain.models import StmSnapshot, SubjectId, UserId
    from discord_bot.infrastructure.memory_store import InProcessMemoryStore
    from tests.fakes.ltm_store import FakeLtmStore

    closed_at = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)
    ltm = FakeLtmStore()
    store = InProcessMemoryStore(ltm_store=ltm, now=lambda: closed_at + timedelta(hours=2))
    await store.save_stm(
        user_id=UserId("student-1"),
        subject_id=SubjectId("algebra"),
        snapshot=StmSnapshot(
            subject_id=SubjectId("algebra"),
            active_intent=None,
            last_turn_at=closed_at,
            confidence=0.9,
            active_specialist=None,
        ),
    )

    await store.load_stm(user_id=UserId("student-1"), subject_id=SubjectId("algebra"))

    assert ltm.facts == []


async def test_clear_stm_also_clears_ltm_facts() -> None:
    from datetime import UTC, datetime

    from discord_bot.domain.models import LtmFact, SubjectId, UserId
    from discord_bot.infrastructure.memory_store import InProcessMemoryStore
    from tests.fakes.ltm_store import FakeLtmStore

    ltm = FakeLtmStore()
    await ltm.record_fact(
        LtmFact(
            user_id=UserId("student-1"),
            subject_id=SubjectId("algebra"),
            topic="límites",
            session_closed_at=datetime(2026, 7, 8, 12, 0, tzinfo=UTC),
        )
    )
    store = InProcessMemoryStore(ltm_store=ltm)

    await store.clear_stm(user_id=UserId("student-1"), subject_id=SubjectId("algebra"))

    assert ltm.facts == []
