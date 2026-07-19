"""DM subject-binding port — remembers a student's explicit DM subject choice."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)


class DmSubjectBinding(Protocol):
    """Persist and read the subject a student bound their DM conversation to."""

    async def bind(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        """Bind the user's DMs to a subject, refreshing the inactivity window."""

    async def bound_subject(self, *, user_id: UserId) -> SubjectId | None:
        """Return the currently bound subject, or None when absent or expired."""

    async def clear(self, *, user_id: UserId) -> None:
        """Forget the user's DM subject binding."""
