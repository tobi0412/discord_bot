"""Scheduled soft DM reminders for published Config Store date milestones."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.subject import SubjectRegistration


class DateReminderRunner(Protocol):
    """Sibling scheduler tick — does not alter A4 LTM follow-up."""

    async def run_for_subject(self, *, registration: SubjectRegistration) -> int:
        """Send due date-reminder DMs; return how many were delivered."""
