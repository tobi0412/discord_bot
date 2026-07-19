"""Unit tests for dynamic Discord guild provisioning."""

from __future__ import annotations

from types import SimpleNamespace

import discord

from discord_bot.adapters.discord.guild_provisioning import (
    ASSISTANT_ROLE_NAME,
    STUDENT_PUBLIC_CHANNEL_NAME,
    STUDENT_ROLE_NAME,
    TEACHER_CRISIS_CHANNEL_NAME,
    TEACHER_DIGEST_CHANNEL_NAME,
    TEACHER_MATERIAL_CHANNEL_NAME,
    TEACHER_ROLE_NAME,
    DiscordGuildProvisioningGateway,
)
from discord_bot.domain.models import GuildId
from discord_bot.domain.subject import (
    GuildProvisioningBlocked,
    GuildSubjectInfrastructure,
)


async def test_existing_channels_and_roles_are_discovered_without_creation() -> None:
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        roles=[
            FakeRole(1, STUDENT_ROLE_NAME),
            FakeRole(2, TEACHER_ROLE_NAME),
            FakeRole(3, ASSISTANT_ROLE_NAME),
        ],
        channels=[
            FakeTextChannel(10, STUDENT_PUBLIC_CHANNEL_NAME),
            FakeTextChannel(11, TEACHER_MATERIAL_CHANNEL_NAME),
            FakeTextChannel(12, TEACHER_DIGEST_CHANNEL_NAME),
            FakeTextChannel(13, TEACHER_CRISIS_CHANNEL_NAME),
        ],
    )
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert result == GuildSubjectInfrastructure(
        guild_id=GuildId("123"),
        guild_name="Sistemas Multiagente",
        student_public_channel_id="10",
        teacher_material_channel_id="11",
        teacher_digest_channel_id="12",
        teacher_crisis_channel_id="13",
        student_role_id="1",
        teacher_role_id="2",
        assistant_role_id="3",
    )
    assert guild.created_roles == []
    assert guild.created_channels == []


async def test_missing_channels_and_roles_are_created() -> None:
    guild = FakeGuild(guild_id=123, name="Sistemas Multiagente")
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert isinstance(result, GuildSubjectInfrastructure)
    assert [role.name for role in guild.created_roles] == [
        STUDENT_ROLE_NAME,
        TEACHER_ROLE_NAME,
        ASSISTANT_ROLE_NAME,
    ]
    assert [channel.name for channel in guild.created_channels] == [
        STUDENT_PUBLIC_CHANNEL_NAME,
        TEACHER_MATERIAL_CHANNEL_NAME,
        TEACHER_DIGEST_CHANNEL_NAME,
        TEACHER_CRISIS_CHANNEL_NAME,
    ]


async def test_missing_permissions_returns_blocked_with_setup_channel() -> None:
    guild = FakeGuild(
        guild_id=123,
        name="Sistemas Multiagente",
        channels=[FakeTextChannel(10, "general")],
        create_role_error=_discord_forbidden(),
    )
    guild.system_channel = guild.text_channels[0]
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(guild))

    result = await gateway.provision_guild(GuildId("123"))

    assert result == GuildProvisioningBlocked(
        guild_id=GuildId("123"),
        reason="missing_permissions",
        setup_channel_id="10",
    )


async def test_unavailable_guild_returns_blocked() -> None:
    gateway = DiscordGuildProvisioningGateway(FakeGuildClient(None))

    result = await gateway.provision_guild(GuildId("123"))

    assert result == GuildProvisioningBlocked(guild_id=GuildId("123"), reason="guild_not_available")


class FakeGuildClient:
    def __init__(self, guild: FakeGuild | None) -> None:
        self._guild = guild

    def get_guild(self, guild_id: int) -> FakeGuild | None:
        if self._guild is None or self._guild.id != guild_id:
            return None
        return self._guild


class FakeGuild:
    def __init__(
        self,
        *,
        guild_id: int,
        name: str,
        roles: list[FakeRole] | None = None,
        channels: list[FakeTextChannel] | None = None,
        create_role_error: Exception | None = None,
        create_channel_error: Exception | None = None,
    ) -> None:
        self.id = guild_id
        self.name = name
        self.roles = roles or []
        self.text_channels = channels or []
        self.system_channel: FakeTextChannel | None = None
        self.created_roles: list[FakeRole] = []
        self.created_channels: list[FakeTextChannel] = []
        self._create_role_error = create_role_error
        self._create_channel_error = create_channel_error

    async def create_role(self, *, name: str, reason: str) -> FakeRole:
        del reason
        if self._create_role_error is not None:
            raise self._create_role_error
        role = FakeRole(100 + len(self.roles), name)
        self.roles.append(role)
        self.created_roles.append(role)
        return role

    async def create_text_channel(self, *, name: str, reason: str) -> FakeTextChannel:
        del reason
        if self._create_channel_error is not None:
            raise self._create_channel_error
        channel = FakeTextChannel(200 + len(self.text_channels), name)
        self.text_channels.append(channel)
        self.created_channels.append(channel)
        return channel


class FakeRole:
    def __init__(self, role_id: int, name: str) -> None:
        self.id = role_id
        self.name = name


class FakeTextChannel:
    def __init__(self, channel_id: int, name: str) -> None:
        self.id = channel_id
        self.name = name


def _discord_forbidden() -> discord.Forbidden:
    response = SimpleNamespace(status=403, reason="Forbidden")
    return discord.Forbidden(response=response, message="missing permissions")
