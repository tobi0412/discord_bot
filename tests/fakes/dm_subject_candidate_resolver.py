"""In-memory DmSubjectCandidateResolver fake for tests."""

from __future__ import annotations

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)


class FakeDmSubjectCandidateResolver:
    """Records eligibility per user; tests drive the candidate lists."""

    def __init__(self, eligible: dict[UserId, tuple[SubjectId, ...]] | None = None) -> None:
        self._eligible = eligible or {}

    async def eligible_subjects(self, user_id: UserId) -> tuple[SubjectId, ...]:
        return self._eligible.get(user_id, ())
