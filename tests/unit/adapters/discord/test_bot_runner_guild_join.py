"""Unit tests for guild join wiring in the Discord client."""

from __future__ import annotations

from unittest.mock import AsyncMock, PropertyMock, patch

import discord
from tests.fakes.slash_command_ingress import make_slash_command_ingress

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


async def test_on_guild_join_replays_guild_commands_into_joined_guild() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=make_slash_command_ingress(),
        guild_join_handler=RecordingGuildJoinHandler(),
    )
    with patch.object(client.tree, "sync", new=AsyncMock(return_value=[])) as sync:
        await client.setup_hook()
        await client.on_guild_join(FakeGuild("123", owner_id="42"))

    joined = discord.Object(id=123)
    names = {command.name for command in client.tree.get_commands(guild=joined)}
    assert "ayuda" in names
    assert "feedback" in names
    assert "actualizar-catedra" in names
    # ADR-0005: the DM-only command must never leak into a guild scope.
    assert "cambiar-materia" not in names
    synced_guild_ids = [
        call.kwargs["guild"].id
        for call in sync.await_args_list
        if call.kwargs.get("guild") is not None
    ]
    assert synced_guild_ids == [123]


def test_register_guild_command_set_captures_guild_commands() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=make_slash_command_ingress(),
    )

    client._register_guild_command_set()

    names = {command.name for command in client._guild_command_set}
    assert {"ayuda", "feedback", "actualizar-catedra"} <= names
    assert "cambiar-materia" not in names


async def test_on_guild_join_without_ingress_skips_command_sync() -> None:
    client = StudentMentionDiscordClient(intents=discord.Intents.default())
    with patch.object(client.tree, "sync", new=AsyncMock(return_value=[])) as sync:
        await client.on_guild_join(FakeGuild("123"))

    assert sync.await_count == 0


async def test_join_time_command_sync_failure_is_contained() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=make_slash_command_ingress(),
    )

    async def flaky_sync(*, guild: discord.Object | None = None) -> list[object]:
        if guild is None:
            return []
        raise RuntimeError("boom")

    with patch.object(client.tree, "sync", new=flaky_sync):
        await client.setup_hook()
        await client.on_guild_join(FakeGuild("123"))


async def test_provisioning_failure_does_not_prevent_command_sync() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=make_slash_command_ingress(),
        guild_join_handler=FailingGuildJoinHandler(),
    )
    with patch.object(client.tree, "sync", new=AsyncMock(return_value=[])) as sync:
        await client.setup_hook()
        await client.on_guild_join(FakeGuild("123"))

    synced_guild_ids = [
        call.kwargs["guild"].id
        for call in sync.await_args_list
        if call.kwargs.get("guild") is not None
    ]
    assert synced_guild_ids == [123]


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
