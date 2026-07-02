"""In-memory MemoryStore fake for tests."""

from __future__ import annotations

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
