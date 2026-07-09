"""Unit tests for guild join wiring in the Discord client."""

from __future__ import annotations

import discord

from discord_bot.adapters.discord.bot_runner import StudentMentionDiscordClient


async def test_on_guild_join_invokes_configured_handler() -> None:
    handler = RecordingGuildJoinHandler()
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        guild_join_handler=handler,
    )

    await client.on_guild_join(FakeGuild("123"))

    assert handler.guild_ids == ["123"]


async def test_on_guild_join_without_handler_is_ignored() -> None:
    client = StudentMentionDiscordClient(intents=discord.Intents.default())

    await client.on_guild_join(FakeGuild("123"))


async def test_on_guild_join_handler_failure_is_contained() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        guild_join_handler=FailingGuildJoinHandler(),
    )

    await client.on_guild_join(FakeGuild("123"))


class RecordingGuildJoinHandler:
    def __init__(self) -> None:
        self.guild_ids: list[str] = []

    async def __call__(self, guild_id: str) -> None:
        self.guild_ids.append(guild_id)


class FailingGuildJoinHandler:
    async def __call__(self, guild_id: str) -> None:
        del guild_id
        raise RuntimeError("boom")


class FakeGuild:
    def __init__(self, guild_id: str) -> None:
        self.id = guild_id
