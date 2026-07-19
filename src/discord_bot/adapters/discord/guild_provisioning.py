"""Discord guild provisioning adapter for dynamic subject onboarding."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import discord

from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
)
from discord_bot.domain.ports.guild_provisioning import GuildProvisioningGateway
from discord_bot.domain.subject import (
    GuildProvisioningBlocked,
    GuildProvisioningResult,
    GuildSubjectInfrastructure,
)

STUDENT_PUBLIC_CHANNEL_NAME = "bot-estudiantes"
TEACHER_MATERIAL_CHANNEL_NAME = "bot-material-docente"
TEACHER_DIGEST_CHANNEL_NAME = "bot-feedback-docente"
TEACHER_CRISIS_CHANNEL_NAME = "bot-crisis-docente"

STUDENT_ROLE_NAME = "Estudiante"
TEACHER_ROLE_NAME = "Docente"
ASSISTANT_ROLE_NAME = "Ayudante"


class DiscordGuildClient(Protocol):
    """Discord client shape needed for guild provisioning."""

    def get_guild(self, guild_id: int) -> discord.Guild | None:
        """Return a cached guild by id."""


class DiscordGuildProvisioningGateway(GuildProvisioningGateway):
    """Discover or create the Discord resources required by subject_registry."""

    def __init__(self, client: DiscordGuildClient) -> None:
        self._client = client

    async def provision_guild(self, guild_id: GuildId) -> GuildProvisioningResult:
        try:
            numeric_guild_id = int(str(guild_id))
        except ValueError:
            return GuildProvisioningBlocked(guild_id=guild_id, reason="invalid_guild_id")

        guild = self._client.get_guild(numeric_guild_id)
        if guild is None:
            return GuildProvisioningBlocked(guild_id=guild_id, reason="guild_not_available")

        try:
            student_role = await _ensure_role(guild, STUDENT_ROLE_NAME)
            teacher_role = await _ensure_role(guild, TEACHER_ROLE_NAME)
            assistant_role = await _ensure_role(guild, ASSISTANT_ROLE_NAME)
            student_public = await _ensure_text_channel(guild, STUDENT_PUBLIC_CHANNEL_NAME)
            teacher_material = await _ensure_text_channel(guild, TEACHER_MATERIAL_CHANNEL_NAME)
            teacher_digest = await _ensure_text_channel(guild, TEACHER_DIGEST_CHANNEL_NAME)
            teacher_crisis = await _ensure_text_channel(guild, TEACHER_CRISIS_CHANNEL_NAME)
        except discord.Forbidden:
            return _blocked(guild=guild, guild_id=guild_id, reason="missing_permissions")
        except discord.HTTPException:
            return _blocked(guild=guild, guild_id=guild_id, reason="discord_api_error")
        except Exception:
            return _blocked(guild=guild, guild_id=guild_id, reason="unexpected_discord_error")

        return GuildSubjectInfrastructure(
            guild_id=guild_id,
            guild_name=str(guild.name),
            student_public_channel_id=DiscordChannelId(str(student_public.id)),
            teacher_material_channel_id=DiscordChannelId(str(teacher_material.id)),
            teacher_digest_channel_id=DiscordChannelId(str(teacher_digest.id)),
            teacher_crisis_channel_id=DiscordChannelId(str(teacher_crisis.id)),
            student_role_id=DiscordRoleId(str(student_role.id)),
            teacher_role_id=DiscordRoleId(str(teacher_role.id)),
            assistant_role_id=DiscordRoleId(str(assistant_role.id)),
        )


async def _ensure_role(guild: discord.Guild, name: str) -> discord.Role:
    existing = _find_by_name(guild.roles, name)
    if existing is not None:
        return existing
    return await guild.create_role(name=name, reason="Discord bot subject onboarding")


async def _ensure_text_channel(guild: discord.Guild, name: str) -> discord.TextChannel:
    existing = _find_by_name(guild.text_channels, name)
    if existing is not None:
        return existing
    return await guild.create_text_channel(name=name, reason="Discord bot subject onboarding")


def _find_by_name[T](items: Sequence[T], name: str) -> T | None:
    normalized = name.casefold()
    for item in items:
        if str(getattr(item, "name", "")).casefold() == normalized:
            return item
    return None


def _blocked(
    *,
    guild: discord.Guild,
    guild_id: GuildId,
    reason: str,
) -> GuildProvisioningBlocked:
    return GuildProvisioningBlocked(
        guild_id=guild_id,
        reason=reason,
        setup_channel_id=_setup_channel_id(guild),
    )


def _setup_channel_id(guild: discord.Guild) -> DiscordChannelId | None:
    system_channel = getattr(guild, "system_channel", None)
    if system_channel is not None:
        return DiscordChannelId(str(system_channel.id))
    text_channels = getattr(guild, "text_channels", ())
    if text_channels:
        return DiscordChannelId(str(text_channels[0].id))
    return None
