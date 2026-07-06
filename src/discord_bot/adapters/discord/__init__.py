"""Discord adapters: events, slash commands, gateway wiring, and outbound writes."""

from discord_bot.adapters.discord.bot_runner import (
    StudentMentionDiscordClient,
    public_mention_intents,
)
from discord_bot.adapters.discord.membership_reader import DiscordMembershipReaderAdapter
from discord_bot.adapters.discord.outbound_dispatcher import (
    DiscordClient,
    DiscordOutboundDispatcher,
)
from discord_bot.adapters.discord.public_mention_gateway import (
    PublicMentionGateway,
    StudentMessageGateway,
)

__all__ = [
    "DiscordClient",
    "DiscordMembershipReaderAdapter",
    "DiscordOutboundDispatcher",
    "PublicMentionGateway",
    "StudentMessageGateway",
    "StudentMentionDiscordClient",
    "public_mention_intents",
]
