"""Shared guild → subject resolution for Discord command gateways."""

from __future__ import annotations

from discord_bot.domain.models import (
    GuildId,
    SubjectId,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry


async def subject_for_guild_or_none(
    registry: SubjectRegistry,
    guild_id: str | None,
) -> SubjectId | None:
    """Resolve a subject for a guild snowflake string, or None when absent."""
    if guild_id is None:
        return None
    return await registry.subject_for_guild(GuildId(guild_id))
