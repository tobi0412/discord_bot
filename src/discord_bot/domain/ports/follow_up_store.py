"""Follow-up store port — opt-in preferences and contact history."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from discord_bot.domain.models import (
    FollowUpPreferences,
    SubjectId,
    UserId,
)


class FollowUpStore(Protocol):
    """Persist follow-up opt-in state partitioned by user_id + subject_id."""

    async def get_preferences(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> FollowUpPreferences:
        """Return stored preferences; follow-up defaults to disabled."""

    async def set_follow_up(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        enabled: bool,
        dm_contactable: bool,
    ) -> None:
        """Persist the student's explicit follow-up decision."""

    async def record_contact(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        at: datetime,
    ) -> None:
        """Record one proactive contact for frequency limiting."""

    async def reset_preferences(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        """Delete the stored profile so the subject's defaults apply again."""

    async def list_contactable(self, *, subject_id: SubjectId) -> tuple[UserId, ...]:
        """Return users with explicit follow-up enabled and DM contactable for the subject."""
