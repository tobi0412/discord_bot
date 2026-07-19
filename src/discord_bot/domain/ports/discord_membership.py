"""Discord membership port — dynamic guild role checks."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import (
    DiscordRoleId,
    GuildId,
    UserId,
)


class DiscordMembershipReader(Protocol):
    """Read current Discord guild membership and role state for a user."""

    async def has_role(
        self,
        *,
        user_id: UserId,
        guild_id: GuildId,
        role_id: DiscordRoleId,
    ) -> bool:
        """Return whether the user currently has role_id in guild_id."""
