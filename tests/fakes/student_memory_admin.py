"""In-memory StudentMemoryAdmin fake for tests."""

from __future__ import annotations

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.turn import StmSnapshot


class FakeStudentMemoryAdmin:
    """Serves scripted summaries and records clears per (user, subject)."""

    def __init__(self) -> None:
        self.snapshots: dict[tuple[UserId, SubjectId], StmSnapshot] = {}
        self.cleared: list[tuple[UserId, SubjectId]] = []

    async def summary(self, *, user_id: UserId, subject_id: SubjectId) -> StmSnapshot | None:
        return self.snapshots.get((user_id, subject_id))

    async def clear(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        self.cleared.append((user_id, subject_id))
        self.snapshots.pop((user_id, subject_id), None)
