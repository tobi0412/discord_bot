"""Follow-up opportunity source port — recently closed sessions per subject."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from discord_bot.domain.models import FollowUpOpportunity, SubjectId


class FollowUpOpportunitySource(Protocol):
    """List learning-continuity opportunities for one subject."""

    async def list_follow_up_opportunities(
        self,
        *,
        subject_id: SubjectId,
        now: datetime,
    ) -> tuple[FollowUpOpportunity, ...]:
        """Return candidate opportunities; the agent enforces eligibility."""
