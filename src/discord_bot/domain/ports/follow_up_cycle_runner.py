"""Scheduled A4 follow-up cycle port."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.subject import SubjectRegistration


class FollowUpCycleRunner(Protocol):
    """Evaluate and send eligible follow-up DMs for one subject."""

    async def run_cycle(self, *, registration: SubjectRegistration) -> int:
        """Return the number of follow-up DMs delivered."""
