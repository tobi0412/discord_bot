"""Runtime in-process MemoryStore implementation."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from discord_bot.domain.models import (
    FollowUpOpportunity,
    StmSnapshot,
    SubjectId,
    UserId,
)

DEFAULT_SESSION_INACTIVITY_TIMEOUT = timedelta(minutes=30)


class InProcessMemoryStore:
    """Volatile STM storage keyed by user_id + subject_id."""

    def __init__(
        self,
        *,
        session_inactivity_timeout: timedelta = DEFAULT_SESSION_INACTIVITY_TIMEOUT,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_inactivity_timeout = session_inactivity_timeout
        self._now = now or (lambda: datetime.now(UTC))
        self._stm: dict[tuple[UserId, SubjectId], StmSnapshot] = {}

    async def load_stm(self, *, user_id: UserId, subject_id: SubjectId) -> StmSnapshot | None:
        key = (user_id, subject_id)
        snapshot = self._stm.get(key)
        if snapshot is None:
            return None
        if snapshot.last_turn_at is None:
            return snapshot
        if self._now() - snapshot.last_turn_at >= self._session_inactivity_timeout:
            del self._stm[key]
            return None
        return snapshot

    async def save_stm(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        snapshot: StmSnapshot,
    ) -> None:
        self._stm[(user_id, subject_id)] = snapshot

    async def list_follow_up_opportunities(
        self,
        *,
        subject_id: SubjectId,
        now: datetime,
    ) -> tuple[FollowUpOpportunity, ...]:
        """Return closed-session opportunities for the subject from retained STM."""
        opportunities: list[FollowUpOpportunity] = []
        for (user_id, stored_subject_id), snapshot in self._stm.items():
            if stored_subject_id != subject_id or snapshot.last_turn_at is None:
                continue
            if now - snapshot.last_turn_at < self._session_inactivity_timeout:
                continue
            opportunities.append(
                FollowUpOpportunity(
                    user_id=user_id,
                    subject_id=subject_id,
                    topic=snapshot.active_intent,
                    session_closed_at=snapshot.last_turn_at,
                )
            )
        return tuple(opportunities)

    async def clear_stm(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        self._stm.pop((user_id, subject_id), None)

    async def load_bound_subject_id(self, *, user_id: UserId) -> SubjectId | None:
        open_snapshots: list[StmSnapshot] = []
        for stored_user_id, subject_id in list(self._stm):
            if stored_user_id != user_id:
                continue
            snapshot = await self.load_stm(user_id=user_id, subject_id=subject_id)
            if snapshot is not None and snapshot.subject_id is not None:
                open_snapshots.append(snapshot)

        if not open_snapshots:
            return None

        latest = max(
            open_snapshots,
            key=lambda snapshot: snapshot.last_turn_at or datetime.min.replace(tzinfo=UTC),
        )
        return latest.subject_id
