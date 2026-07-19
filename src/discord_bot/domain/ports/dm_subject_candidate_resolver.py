"""DM subject candidate resolver port."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)


class DmSubjectCandidateResolver(Protocol):
    """Return subjects a user may choose among in DM."""

    async def eligible_subjects(self, user_id: UserId) -> tuple[SubjectId, ...]:
        """Return stable sorted DM-eligible subjects."""
