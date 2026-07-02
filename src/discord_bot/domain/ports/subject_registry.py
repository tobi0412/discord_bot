"""Subject registry port — bootstrap mappings for routing and authorization."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import GuildId, SubjectId, UserId


class SubjectRegistry(Protocol):
    """Lookup guild-to-subject mappings and DM-eligible subjects per user."""

    async def subject_for_guild(self, guild_id: GuildId) -> SubjectId | None:
        """Return the subject bound to a guild, or None when unmapped."""

    async def eligible_subjects(self, user_id: UserId) -> list[SubjectId]:
        """Return subjects the user may choose among in DM disambiguation."""
