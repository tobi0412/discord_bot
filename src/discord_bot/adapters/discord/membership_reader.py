"""Discord implementation of dynamic membership checks."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, cast

import discord

from discord_bot.domain.models import DiscordRoleId, GuildId, UserId
from discord_bot.domain.ports.discord_membership import DiscordMembershipReader


class DiscordMemberRole(Protocol):
    id: object


class DiscordMember(Protocol):
    roles: Sequence[DiscordMemberRole]


class DiscordGuildWithMembers(Protocol):
    def get_member(self, user_id: int) -> object | None:
        """Return cached member if present."""

    async def fetch_member(self, user_id: int) -> object:
        """Fetch member from Discord."""


class DiscordMembershipClient(Protocol):
    def get_guild(self, guild_id: int) -> object | None:
        """Return cached guild if present."""

    async def fetch_guild(self, guild_id: int) -> object:
        """Fetch guild from Discord."""


class DiscordMembershipReaderAdapter(DiscordMembershipReader):
    """Read current guild role membership through discord.py."""

    def __init__(self, client: DiscordMembershipClient) -> None:
        self._client = client

    async def has_role(
        self,
        *,
        user_id: UserId,
        guild_id: GuildId,
        role_id: DiscordRoleId,
    ) -> bool:
        user_snowflake = _parse_snowflake(str(user_id))
        guild_snowflake = _parse_snowflake(str(guild_id))
        if user_snowflake is None or guild_snowflake is None:
            return False

        guild = await self._guild(guild_snowflake)
        if guild is None:
            return False

        member = await self._member(guild, user_snowflake)
        if member is None:
            return False

        return any(str(role.id) == str(role_id) for role in member.roles)

    async def _guild(self, guild_id: int) -> DiscordGuildWithMembers | None:
        candidate = self._client.get_guild(guild_id)
        if candidate is None:
            try:
                candidate = await self._client.fetch_guild(guild_id)
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                return None
        if not callable(getattr(candidate, "get_member", None)) or not callable(
            getattr(candidate, "fetch_member", None)
        ):
            return None
        return cast(DiscordGuildWithMembers, candidate)

    async def _member(
        self,
        guild: DiscordGuildWithMembers,
        user_id: int,
    ) -> DiscordMember | None:
        candidate = guild.get_member(user_id)
        if candidate is None:
            try:
                candidate = await guild.fetch_member(user_id)
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                return None
        if not hasattr(candidate, "roles"):
            return None
        return cast(DiscordMember, candidate)


def _parse_snowflake(raw_value: str) -> int | None:
    if raw_value.strip() == "":
        return None
    try:
        return int(raw_value)
    except ValueError:
        return None
