"""Unit tests for guild join wiring in the Discord client."""

from __future__ import annotations

from unittest.mock import PropertyMock, patch

import discord

from discord_bot.adapters.discord.bot_runner import StudentMentionDiscordClient


async def test_on_guild_join_invokes_configured_handler() -> None:
    handler = RecordingGuildJoinHandler()
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        guild_join_handler=handler,
    )

    await client.on_guild_join(FakeGuild("123", owner_id="42"))

    assert handler.guild_ids == ["123"]
    assert handler.owner_ids == ["42"]


async def test_on_guild_join_without_owner_passes_none() -> None:
    handler = RecordingGuildJoinHandler()
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        guild_join_handler=handler,
    )

    await client.on_guild_join(FakeGuild("123"))

    assert handler.owner_ids == [None]


async def test_on_guild_join_without_handler_is_ignored() -> None:
    client = StudentMentionDiscordClient(intents=discord.Intents.default())

    await client.on_guild_join(FakeGuild("123"))


async def test_on_guild_join_handler_failure_is_contained() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        guild_join_handler=FailingGuildJoinHandler(),
    )

    await client.on_guild_join(FakeGuild("123"))


async def test_on_ready_syncs_guild_surfaces_once() -> None:
    handler = RecordingGuildJoinHandler()
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        guild_surface_sync_handler=handler,
    )

    with patch.object(
        StudentMentionDiscordClient,
        "guilds",
        new_callable=PropertyMock,
        return_value=[FakeGuild("111"), FakeGuild("222")],
    ):
        await client.on_ready()
        await client.on_ready()

    assert handler.guild_ids == ["111", "222"]


async def test_on_ready_without_surface_sync_handler_is_ignored() -> None:
    client = StudentMentionDiscordClient(intents=discord.Intents.default())

    with patch.object(
        StudentMentionDiscordClient,
        "guilds",
        new_callable=PropertyMock,
        return_value=[FakeGuild("111")],
    ):
        await client.on_ready()


class RecordingGuildJoinHandler:
    def __init__(self) -> None:
        self.guild_ids: list[str] = []
        self.owner_ids: list[str | None] = []

    async def __call__(self, guild_id: str, owner_user_id: str | None = None) -> None:
        self.guild_ids.append(guild_id)
        self.owner_ids.append(owner_user_id)


class FailingGuildJoinHandler:
    async def __call__(self, guild_id: str, owner_user_id: str | None = None) -> None:
        del guild_id, owner_user_id
        raise RuntimeError("boom")


class FakeGuild:
    def __init__(self, guild_id: str, owner_id: str | None = None) -> None:
        self.id = guild_id
        self.owner_id = owner_id
