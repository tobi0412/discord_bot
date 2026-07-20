"""discord.py client wiring for the public mention gateway."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Self, cast

import discord
from discord import app_commands
from discord.ext import tasks

from discord_bot.adapters.discord.feedback_command_gateway import FeedbackCommandGateway
from discord_bot.adapters.discord.follow_up_command_gateway import FollowUpCommandGateway
from discord_bot.adapters.discord.memory_command_gateway import MemoryCommandGateway
from discord_bot.adapters.discord.message_helpers import DiscordMessage
from discord_bot.adapters.discord.public_mention_gateway import PublicMentionGateway
from discord_bot.adapters.discord.subject_switch_command_gateway import (
    SubjectSwitchCommandGateway,
    register_subject_switch_command,
)
from discord_bot.adapters.discord.teacher_command_gateway import TeacherCommandGateway
from discord_bot.adapters.discord.teacher_slash_commands import (
    register_feedback_commands,
    register_follow_up_commands,
    register_memory_commands,
    register_teacher_commands,
)

LOGGER = logging.getLogger(__name__)

# Keep in sync with ``adapters.scheduler.DEFAULT_TICK_INTERVAL_SECONDS``.
_DEFAULT_TICK_INTERVAL_SECONDS = 3600.0

GuildIdsProvider = Callable[[], Awaitable[tuple[str, ...]]]
SchedulerTick = Callable[[], Awaitable[None]]
GuildJoinHandler = Callable[[str], Awaitable[None]]
StudentClientWire = Callable[["StudentMentionDiscordClient"], "StudentClientDeps"]


@dataclass(frozen=True, slots=True)
class StudentClientDeps:
    """Collaborators that make ``StudentMentionDiscordClient`` fully formed."""

    gateway: PublicMentionGateway
    teacher_command_gateway: TeacherCommandGateway
    follow_up_command_gateway: FollowUpCommandGateway
    feedback_command_gateway: FeedbackCommandGateway
    memory_command_gateway: MemoryCommandGateway
    subject_switch_command_gateway: SubjectSwitchCommandGateway
    slash_guild_ids_provider: GuildIdsProvider
    scheduler_tick: SchedulerTick
    guild_join_handler: GuildJoinHandler
    tick_interval_seconds: float = _DEFAULT_TICK_INTERVAL_SECONDS


class StudentMentionDiscordClient(discord.Client):
    """Discord client that forwards message events to PublicMentionGateway."""

    def __init__(
        self,
        *,
        intents: discord.Intents,
        gateway: PublicMentionGateway | None = None,
        teacher_command_gateway: TeacherCommandGateway | None = None,
        follow_up_command_gateway: FollowUpCommandGateway | None = None,
        feedback_command_gateway: FeedbackCommandGateway | None = None,
        memory_command_gateway: MemoryCommandGateway | None = None,
        subject_switch_command_gateway: SubjectSwitchCommandGateway | None = None,
        slash_guild_ids_provider: GuildIdsProvider | None = None,
        scheduler_tick: SchedulerTick | None = None,
        tick_interval_seconds: float = _DEFAULT_TICK_INTERVAL_SECONDS,
        guild_join_handler: GuildJoinHandler | None = None,
        wire: StudentClientWire | None = None,
    ) -> None:
        super().__init__(intents=intents)
        if wire is not None:
            deps = wire(self)
            gateway = deps.gateway
            teacher_command_gateway = deps.teacher_command_gateway
            follow_up_command_gateway = deps.follow_up_command_gateway
            feedback_command_gateway = deps.feedback_command_gateway
            memory_command_gateway = deps.memory_command_gateway
            subject_switch_command_gateway = deps.subject_switch_command_gateway
            slash_guild_ids_provider = deps.slash_guild_ids_provider
            scheduler_tick = deps.scheduler_tick
            tick_interval_seconds = deps.tick_interval_seconds
            guild_join_handler = deps.guild_join_handler
        self.gateway = gateway
        self.teacher_command_gateway = teacher_command_gateway
        self.follow_up_command_gateway = follow_up_command_gateway
        self.feedback_command_gateway = feedback_command_gateway
        self.memory_command_gateway = memory_command_gateway
        self.subject_switch_command_gateway = subject_switch_command_gateway
        self.slash_guild_ids_provider = slash_guild_ids_provider
        self.scheduler_tick = scheduler_tick
        self.guild_join_handler = guild_join_handler
        self.tree = app_commands.CommandTree(self)
        self._scheduler_loop: tasks.Loop[Any] | None = None
        if scheduler_tick is not None:
            self._scheduler_loop = self._build_scheduler_loop(tick_interval_seconds)
        # Scaffolding for the outbound edit-target path (issue #33). No producer
        # populates this yet: a future slash/component gateway must register
        # interactions here (e.g. from `on_interaction`). Until then edit-target
        # dispatch fails closed with `interaction_not_found`.
        self._interaction_cache: dict[int, discord.Interaction] = {}

    def _build_scheduler_loop(self, tick_interval_seconds: float) -> tasks.Loop[Any]:
        loop = tasks.loop(seconds=tick_interval_seconds)(self._run_scheduler_tick)
        loop.before_loop(self._before_scheduler_loop)
        return loop

    async def _run_scheduler_tick(self) -> None:
        if self.scheduler_tick is None:
            return
        try:
            await self.scheduler_tick()
        except Exception:
            LOGGER.exception("scheduler tick failed")

    async def _before_scheduler_loop(self) -> None:
        await self.wait_until_ready()

    @classmethod
    def wired(
        cls,
        *,
        intents: discord.Intents,
        wire: StudentClientWire,
    ) -> Self:
        """Construct a fully formed client; ``wire`` runs inside ``__init__``."""
        return cls(intents=intents, wire=wire)

    def get_interaction(self, interaction_id: int) -> discord.Interaction | None:
        """Return a cached interaction for outbound edit delivery."""
        return self._interaction_cache.get(interaction_id)

    async def setup_hook(self) -> None:
        """Register slash commands, sync per guild, and start the scheduler."""
        if self._scheduler_loop is not None and not self._scheduler_loop.is_running():
            self._scheduler_loop.start()
        registered = False
        if self.teacher_command_gateway is not None:
            register_teacher_commands(self.tree, self.teacher_command_gateway)
            registered = True
        if self.follow_up_command_gateway is not None:
            register_follow_up_commands(self.tree, self.follow_up_command_gateway)
            registered = True
        if self.feedback_command_gateway is not None:
            register_feedback_commands(self.tree, self.feedback_command_gateway)
            registered = True
        if self.memory_command_gateway is not None:
            register_memory_commands(self.tree, self.memory_command_gateway)
            registered = True
        if registered and self.slash_guild_ids_provider is not None:
            try:
                guild_ids = await self.slash_guild_ids_provider()
            except Exception:
                LOGGER.exception("failed to load registered guilds for slash sync")
                guild_ids = ()
            for guild_id in guild_ids:
                guild = discord.Object(id=int(guild_id))
                self.tree.copy_global_to(guild=guild)
                try:
                    await self.tree.sync(guild=guild)
                except discord.HTTPException:
                    LOGGER.exception("slash command sync failed for guild %s", guild_id)
        if self.subject_switch_command_gateway is not None:
            # The guild-only commands above live in the global scope only so
            # copy_global_to could replicate them into each guild (already synced
            # per-guild). Clear that global scope before adding the DM-only command
            # so the global sync publishes ONLY it -- otherwise every guild-only
            # command leaks into all guilds and DMs. Guild dispatch still resolves
            # via the per-guild copies. Adding the DM-only command after the loop
            # is also what keeps it out of guild command lists (ADR-0005).
            self.tree.clear_commands(guild=None)
            register_subject_switch_command(self.tree, self.subject_switch_command_gateway)
            try:
                await self.tree.sync()
            except discord.HTTPException:
                LOGGER.exception("global slash command sync failed")

    async def close(self) -> None:
        """Cancel the scheduler loop, then close the Discord connection."""
        loop = self._scheduler_loop
        if loop is not None and loop.is_running():
            task = loop.get_task()
            loop.cancel()
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        await super().close()

    async def on_message(self, message: discord.Message) -> None:
        """Handle one Discord message event."""
        if self.gateway is None or self.user is None:
            return
        try:
            await self.gateway.handle_message(
                message=cast(DiscordMessage, message),
                bot_user_id=str(self.user.id),
            )
        except Exception:
            LOGGER.exception("public mention gateway failed")

    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Provision subject infrastructure when the bot joins a guild."""
        if self.guild_join_handler is None:
            return
        try:
            await self.guild_join_handler(str(guild.id))
        except Exception:
            LOGGER.exception("guild join provisioning failed for guild %s", guild.id)


def public_mention_intents() -> discord.Intents:
    """Return Discord intents required by the public mention gateway."""
    intents = discord.Intents.default()
    intents.message_content = True
    intents.members = True
    return intents
