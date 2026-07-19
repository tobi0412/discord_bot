"""Feedback intake port — voluntary student feedback without a full student turn."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import SubjectId
from discord_bot.domain.turn import SpecialistReply


class FeedbackIntake(Protocol):
    """Store voluntary feedback for one subject."""

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
    ) -> SpecialistReply:
        """Classify and store one feedback message."""
