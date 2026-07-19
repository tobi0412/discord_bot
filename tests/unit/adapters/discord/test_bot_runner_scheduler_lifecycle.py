"""Lifecycle tests for the Discord client scheduler loop."""

from __future__ import annotations

import asyncio

import discord

from discord_bot.adapters.discord.bot_runner import StudentMentionDiscordClient


async def test_close_cancels_running_scheduler_loop() -> None:
    """close() must cancel the ext.tasks loop so ticks do not leak across restarts."""
    started = asyncio.Event()
    released = asyncio.Event()

    async def hanging_tick() -> None:
        started.set()
        await released.wait()

    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        scheduler_tick=hanging_tick,
        tick_interval_seconds=60.0,
    )
    # Unit tests never log in; mark the client ready so before_loop can proceed.
    client._ready = asyncio.Event()
    client._ready.set()

    await client.setup_hook()
    assert client._scheduler_loop is not None
    assert client._scheduler_loop.is_running()

    await asyncio.wait_for(started.wait(), timeout=1.0)
    await client.close()

    assert not client._scheduler_loop.is_running()
    released.set()


async def test_scheduler_tick_failure_does_not_stop_the_loop() -> None:
    """One failing tick must be logged and the loop must keep running."""
    calls = 0
    second_tick = asyncio.Event()

    async def flaky_tick() -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("tick blew up")
        second_tick.set()

    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        scheduler_tick=flaky_tick,
        tick_interval_seconds=0.05,
    )
    client._ready = asyncio.Event()
    client._ready.set()

    await client.setup_hook()
    await asyncio.wait_for(second_tick.wait(), timeout=1.0)
    await client.close()

    assert calls >= 2
