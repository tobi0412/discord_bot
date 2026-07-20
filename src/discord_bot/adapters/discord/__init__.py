"""Discord adapters: events, slash commands, gateway wiring, and outbound writes."""

from discord_bot.adapters.discord.bot_runner import (
    StudentClientDeps,
    StudentMentionDiscordClient,
    public_mention_intents,
)
from discord_bot.adapters.discord.crisis_thread_gateway import DiscordCrisisThreadGateway
from discord_bot.adapters.discord.guild_provisioning import DiscordGuildProvisioningGateway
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
from discord_bot.adapters.discord.slash_command_ingress import SlashCommandIngress
from discord_bot.adapters.discord.subject_switch_command_gateway import (
    SubjectSwitchCommandGateway,
)
from discord_bot.adapters.discord.teacher_command_gateway import TeacherCommandGateway

__all__ = [
    "DiscordClient",
    "DiscordCrisisThreadGateway",
    "DiscordGuildProvisioningGateway",
    "DiscordMembershipReaderAdapter",
    "DiscordOutboundDispatcher",
    "RetryingOutboundDispatcher",
    "SlashCommandIngress",
    "SubjectSwitchCommandGateway",
    "TeacherCommandGateway",
    "PublicMentionGateway",
    "StudentClientDeps",
    "StudentMessageGateway",
    "StudentMentionDiscordClient",
    "public_mention_intents",
]
