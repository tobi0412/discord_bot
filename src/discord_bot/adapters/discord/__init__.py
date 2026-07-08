"""Discord adapters: events, slash commands, gateway wiring, and outbound writes."""

from discord_bot.adapters.discord.bot_runner import (
    StudentMentionDiscordClient,
    public_mention_intents,
)
from discord_bot.adapters.discord.crisis_thread_gateway import DiscordCrisisThreadGateway
from discord_bot.adapters.discord.membership_reader import DiscordMembershipReaderAdapter
from discord_bot.adapters.discord.outbound_dispatcher import (
    DiscordClient,
    DiscordOutboundDispatcher,
)
from discord_bot.adapters.discord.public_mention_gateway import (
    PublicMentionGateway,
    StudentMessageGateway,
)
from discord_bot.adapters.discord.retrying_outbound_dispatcher import RetryingOutboundDispatcher
from discord_bot.adapters.discord.teacher_command_gateway import TeacherCommandGateway

__all__ = [
    "DiscordClient",
    "DiscordCrisisThreadGateway",
    "DiscordMembershipReaderAdapter",
    "DiscordOutboundDispatcher",
    "RetryingOutboundDispatcher",
    "TeacherCommandGateway",
    "PublicMentionGateway",
    "StudentMessageGateway",
    "StudentMentionDiscordClient",
    "public_mention_intents",
]
