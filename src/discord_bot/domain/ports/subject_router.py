"""Subject routing port — resolves which subject_id applies to a turn."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from discord_bot.domain.models import (
    GuildId,
    SubjectId,
    UserId,
)
from discord_bot.domain.subject import SubjectResolution


@dataclass(frozen=True, slots=True)
class SubjectRouterRequest:
    """Inputs for one subject-resolution attempt."""

    user_id: UserId
    guild_id: GuildId | None = None
    bound_subject_id: SubjectId | None = None
    switched_subject_id: SubjectId | None = None


class SubjectRouter(Protocol):
    """Resolve subject_id for a turn from guild context or DM binding rules."""

    async def resolve(self, request: SubjectRouterRequest) -> SubjectResolution:
        """Return how the turn's subject was resolved, or why it was not."""
