"""LTM store port — minimal cross-session learning facts."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import LtmFact, SubjectId, UserId


class LtmStore(Protocol):
    """Persist minimal learning facts partitioned by user_id + subject_id."""

    async def record_fact(self, fact: LtmFact) -> None:
        """Store one closed-session learning fact (topic only, never raw content)."""

    async def latest_topic(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> LtmFact | None:
        """Return the most recent fact for continuity, if any."""

    async def clear_facts(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        """Delete the student's facts for one subject partition."""
