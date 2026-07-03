"""Discord adapters: events, slash commands, gateway wiring, and outbound writes."""

from discord_bot.adapters.discord.outbound_dispatcher import (
    DiscordClient,
    DiscordOutboundDispatcher,
)

__all__ = [
    "DiscordClient",
    "DiscordOutboundDispatcher",
]
