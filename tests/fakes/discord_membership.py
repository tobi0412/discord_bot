"""Test fake for DiscordMembershipReader."""

from __future__ import annotations

from dataclasses import dataclass, field

from discord_bot.domain.models import (
    DiscordRoleId,
    GuildId,
    UserId,
)
from discord_bot.domain.ports.discord_membership import DiscordMembershipReader


@dataclass
class FakeDiscordMembershipReader(DiscordMembershipReader):
    """In-memory role membership keyed by user and guild."""

    roles_by_user_and_guild: dict[tuple[UserId, GuildId], set[DiscordRoleId]] = field(
        default_factory=dict
    )

    async def has_role(
        self,
        *,
        user_id: UserId,
        guild_id: GuildId,
        role_id: DiscordRoleId,
    ) -> bool:
        return role_id in self.roles_by_user_and_guild.get((user_id, guild_id), set())

    def grant_role(
        self,
        *,
        user_id: UserId,
        guild_id: GuildId,
        role_id: DiscordRoleId,
    ) -> None:
        self.roles_by_user_and_guild.setdefault((user_id, guild_id), set()).add(role_id)
