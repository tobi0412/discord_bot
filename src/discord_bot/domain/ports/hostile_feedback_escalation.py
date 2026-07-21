"""Hostile feedback escalation — teacher moderation notice for hate/attacks."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.feedback import HostileFeedbackEscalationResult, HostileFeedbackNotice


class HostileFeedbackEscalation(Protocol):
    """Notify the configured teacher authority about hostile voluntary feedback."""

    async def notify(self, notice: HostileFeedbackNotice) -> HostileFeedbackEscalationResult:
        """Publish one anonymized moderation notice for the subject."""
