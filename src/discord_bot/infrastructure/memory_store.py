"""Runtime in-process MemoryStore implementation."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from discord_bot.domain.models import StmSnapshot, SubjectId, UserId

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
