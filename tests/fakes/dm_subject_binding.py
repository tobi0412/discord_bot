"""In-memory DmSubjectBinding fake for tests."""

from __future__ import annotations

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)


class FakeDmSubjectBinding:
    """Records the last bound subject per user; no expiry (tests drive timing)."""

    def __init__(self) -> None:
        self.bindings: dict[UserId, SubjectId] = {}

    async def bind(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        self.bindings[user_id] = subject_id

    async def bound_subject(self, *, user_id: UserId) -> SubjectId | None:
        return self.bindings.get(user_id)

    async def clear(self, *, user_id: UserId) -> None:
        self.bindings.pop(user_id, None)
