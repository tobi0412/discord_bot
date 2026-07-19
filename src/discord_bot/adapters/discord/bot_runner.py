"""discord.py client wiring for the public mention gateway."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from typing import Any, Self, cast

import discord
from discord import app_commands

from discord_bot.adapters.discord.feedback_command_gateway import FeedbackCommandGateway
from discord_bot.adapters.discord.follow_up_command_gateway import FollowUpCommandGateway
from discord_bot.adapters.discord.memory_command_gateway import MemoryCommandGateway
from discord_bot.adapters.discord.public_mention_gateway import DiscordMessage, PublicMentionGateway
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

GuildIdsProvider = Callable[[], Awaitable[tuple[str, ...]]]
BackgroundRunner = Callable[[], Coroutine[Any, Any, None]]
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
    scheduler_runner: BackgroundRunner
    guild_join_handler: GuildJoinHandler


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
        scheduler_runner: BackgroundRunner | None = None,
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
            scheduler_runner = deps.scheduler_runner
            guild_join_handler = deps.guild_join_handler
        self.gateway = gateway
        self.teacher_command_gateway = teacher_command_gateway
        self.follow_up_command_gateway = follow_up_command_gateway
        self.feedback_command_gateway = feedback_command_gateway
        self.memory_command_gateway = memory_command_gateway
        self.subject_switch_command_gateway = subject_switch_command_gateway
        self.slash_guild_ids_provider = slash_guild_ids_provider
        self.scheduler_runner = scheduler_runner
        self.guild_join_handler = guild_join_handler
        self.tree = app_commands.CommandTree(self)
        self._scheduler_task: asyncio.Task[None] | None = None
        # Scaffolding for the outbound edit-target path (issue #33). No producer
        # populates this yet: a future slash/component gateway must register
        # interactions here (e.g. from `on_interaction`). Until then edit-target
        # dispatch fails closed with `interaction_not_found`.
        self._interaction_cache: dict[int, discord.Interaction] = {}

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
        if self.scheduler_runner is not None:
            self._scheduler_task = asyncio.create_task(self.scheduler_runner())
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
