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

from discord_bot.adapters.discord.message_helpers import DiscordMessage
from discord_bot.adapters.discord.public_mention_gateway import PublicMentionGateway
from discord_bot.adapters.discord.slash_command_ingress import SlashCommandIngress
from discord_bot.adapters.scheduler import DEFAULT_TICK_INTERVAL_SECONDS

LOGGER = logging.getLogger(__name__)

GuildIdsProvider = Callable[[], Awaitable[tuple[str, ...]]]
SchedulerTick = Callable[[], Awaitable[None]]
GuildJoinHandler = Callable[[str, str | None], Awaitable[None]]
GuildSurfaceSyncHandler = Callable[[str], Awaitable[None]]
StudentClientWire = Callable[["StudentMentionDiscordClient"], "StudentClientDeps"]


@dataclass(frozen=True, slots=True)
class StudentClientDeps:
    """Collaborators that make ``StudentMentionDiscordClient`` fully formed."""

    gateway: PublicMentionGateway
    slash_command_ingress: SlashCommandIngress
    slash_guild_ids_provider: GuildIdsProvider
    scheduler_tick: SchedulerTick
    guild_join_handler: GuildJoinHandler
    guild_surface_sync_handler: GuildSurfaceSyncHandler | None = None
    tick_interval_seconds: float = DEFAULT_TICK_INTERVAL_SECONDS


class StudentMentionDiscordClient(discord.Client):
    """Discord client that forwards message events to PublicMentionGateway."""

    def __init__(
        self,
        *,
        intents: discord.Intents,
        gateway: PublicMentionGateway | None = None,
        slash_command_ingress: SlashCommandIngress | None = None,
        slash_guild_ids_provider: GuildIdsProvider | None = None,
        scheduler_tick: SchedulerTick | None = None,
        tick_interval_seconds: float = DEFAULT_TICK_INTERVAL_SECONDS,
        guild_join_handler: GuildJoinHandler | None = None,
        guild_surface_sync_handler: GuildSurfaceSyncHandler | None = None,
        wire: StudentClientWire | None = None,
    ) -> None:
        super().__init__(intents=intents)
        if wire is not None:
            deps = wire(self)
            gateway = deps.gateway
            slash_command_ingress = deps.slash_command_ingress
            slash_guild_ids_provider = deps.slash_guild_ids_provider
            scheduler_tick = deps.scheduler_tick
            tick_interval_seconds = deps.tick_interval_seconds
            guild_join_handler = deps.guild_join_handler
            guild_surface_sync_handler = deps.guild_surface_sync_handler
        self.gateway = gateway
        self.slash_command_ingress = slash_command_ingress
        self.slash_guild_ids_provider = slash_guild_ids_provider
        self.scheduler_tick = scheduler_tick
        self.guild_join_handler = guild_join_handler
        self.guild_surface_sync_handler = guild_surface_sync_handler
        self.tree = app_commands.CommandTree(self)
        self._scheduler_loop: tasks.Loop[Any] | None = None
        if scheduler_tick is not None:
            self._scheduler_loop = self._build_scheduler_loop(tick_interval_seconds)
        # Scaffolding for the outbound edit-target path (issue #33). No producer
        # populates this yet: a future slash/component gateway must register
        # interactions here (e.g. from `on_interaction`). Until then edit-target
        # dispatch fails closed with `interaction_not_found`.
        self._interaction_cache: dict[int, discord.Interaction] = {}
        self._startup_surface_sync_done = False
        # Guild command set captured by setup_hook (before the ADR-0005 global
        # clear) so on_guild_join can republish commands for re-invited or
        # brand-new guilds — Discord drops guild commands on kick (#193).
        self._guild_command_set: tuple[
            app_commands.Command[Any, ..., Any] | app_commands.Group | app_commands.ContextMenu,
            ...,
        ] = ()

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
        if self.slash_command_ingress is not None:
            self._register_guild_command_set()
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
        if self.slash_command_ingress is not None:
            # The guild-only commands above live in the global scope only so
            # copy_global_to could replicate them into each guild (already synced
            # per-guild). Clear that global scope before adding the DM-only command
            # so the global sync publishes ONLY it -- otherwise every guild-only
            # command leaks into all guilds and DMs. Guild dispatch still resolves
            # via the per-guild copies. Adding the DM-only command after the loop
            # is also what keeps it out of guild command lists (ADR-0005).
            self.tree.clear_commands(guild=None)
            self.slash_command_ingress.register_dm_commands(self.tree)
            try:
                await self.tree.sync()
            except discord.HTTPException:
                LOGGER.exception("global slash command sync failed")

    def _register_guild_command_set(self) -> None:
        """Register guild commands into the global scope and stash them for joins."""
        if self.slash_command_ingress is None:
            return
        self.slash_command_ingress.register_guild_commands(self.tree)
        self._guild_command_set = tuple(self.tree.get_commands())

    async def _sync_guild_commands(self, guild_id: int) -> None:
        """Replay the stashed guild command set into one guild and sync it."""
        if not self._guild_command_set:
            return
        guild = discord.Object(id=guild_id)
        for command in self._guild_command_set:
            self.tree.add_command(command, guild=guild, override=True)
        await self.tree.sync(guild=guild)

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

    async def on_ready(self) -> None:
        """Re-sync channel/role overwrites once per process after the cache is ready."""
        if self._startup_surface_sync_done or self.guild_surface_sync_handler is None:
            return
        self._startup_surface_sync_done = True
        for guild in self.guilds:
            try:
                await self.guild_surface_sync_handler(str(guild.id))
            except Exception:
                LOGGER.exception(
                    "startup guild surface sync failed for guild %s",
                    guild.id,
                )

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

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """Route component interactions (DM picker / config / crisis) before slash handling."""
        if interaction.type is not discord.InteractionType.component:
            return
        try:
            if self.gateway is not None and await self.gateway.handle_component_interaction(
                interaction
            ):
                return
            if self.slash_command_ingress is not None:
                await self.slash_command_ingress.handle_component_interaction(interaction)
        except Exception:
            LOGGER.exception("component interaction failed")

    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Provision subject infrastructure and republish slash commands on join."""
        if self.guild_join_handler is not None:
            owner_user_id = str(guild.owner_id) if guild.owner_id is not None else None
            try:
                await self.guild_join_handler(str(guild.id), owner_user_id)
            except Exception:
                LOGGER.exception("guild join provisioning failed for guild %s", guild.id)
        try:
            await self._sync_guild_commands(int(guild.id))
        except Exception:
            LOGGER.exception("join-time slash command sync failed for guild %s", guild.id)


def public_mention_intents() -> discord.Intents:
    """Return Discord intents required by the public mention gateway."""
    intents = discord.Intents.default()
    intents.message_content = True
    intents.members = True
    return intents
