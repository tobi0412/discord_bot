"""Unit tests for StoreDmSubjectBinding (lazy 30-min expiry, refresh on bind)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from langgraph.store.memory import InMemoryStore

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.graph.memory.dm_binding import StoreDmSubjectBinding

_USER = UserId("u1")
_SUBJECT = SubjectId("algebra")
_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)


def _binding(clock: list[datetime]) -> StoreDmSubjectBinding:
    return StoreDmSubjectBinding(
        store=InMemoryStore(), now=lambda: clock[0], ttl=timedelta(minutes=30)
    )


async def test_bind_then_read_returns_subject() -> None:
    binding = _binding([_NOW])
    await binding.bind(user_id=_USER, subject_id=_SUBJECT)
    assert await binding.bound_subject(user_id=_USER) == _SUBJECT


async def test_bound_subject_none_when_absent() -> None:
    assert await _binding([_NOW]).bound_subject(user_id=_USER) is None


async def test_expired_binding_reads_as_none_and_is_deleted() -> None:
    clock = [_NOW]
    binding = _binding(clock)
    await binding.bind(user_id=_USER, subject_id=_SUBJECT)
    clock[0] = _NOW + timedelta(minutes=31)
    assert await binding.bound_subject(user_id=_USER) is None
    # entry was deleted, not just filtered: rewinding the clock still finds nothing
    clock[0] = _NOW
    assert await binding.bound_subject(user_id=_USER) is None


async def test_exactly_at_ttl_expires() -> None:
    clock = [_NOW]
    binding = _binding(clock)
    await binding.bind(user_id=_USER, subject_id=_SUBJECT)
    clock[0] = _NOW + timedelta(minutes=30)
    assert await binding.bound_subject(user_id=_USER) is None


async def test_bind_refreshes_the_window() -> None:
    clock = [_NOW]
    binding = _binding(clock)
    await binding.bind(user_id=_USER, subject_id=_SUBJECT)
    clock[0] = _NOW + timedelta(minutes=20)
    await binding.bind(user_id=_USER, subject_id=_SUBJECT)
    clock[0] = _NOW + timedelta(minutes=45)  # 25 min after the refresh
    assert await binding.bound_subject(user_id=_USER) == _SUBJECT


async def test_clear_removes_binding() -> None:
    binding = _binding([_NOW])
    await binding.bind(user_id=_USER, subject_id=_SUBJECT)
    await binding.clear(user_id=_USER)
    assert await binding.bound_subject(user_id=_USER) is None
