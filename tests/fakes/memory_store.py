"""In-memory MemoryStore fake for tests."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.domain.models import StmSnapshot, SubjectId, UserId


class FakeMemoryStore:
    """Partitioned STM storage keyed by (user_id, subject_id)."""

    def __init__(self) -> None:
        self._stm: dict[tuple[UserId, SubjectId], StmSnapshot] = {}

    async def load_stm(self, *, user_id: UserId, subject_id: SubjectId) -> StmSnapshot | None:
        return self._stm.get((user_id, subject_id))

    async def save_stm(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        snapshot: StmSnapshot,
    ) -> None:
        self._stm[(user_id, subject_id)] = snapshot

    async def clear_stm(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        self._stm.pop((user_id, subject_id), None)

    async def load_bound_subject_id(self, *, user_id: UserId) -> SubjectId | None:
        snapshots = [
            snapshot
            for (stored_user_id, _), snapshot in self._stm.items()
            if stored_user_id == user_id and snapshot.subject_id is not None
        ]
        if not snapshots:
            return None
        latest = max(
            snapshots,
            key=lambda snapshot: snapshot.last_turn_at or datetime.min.replace(tzinfo=UTC),
        )
        return latest.subject_id
