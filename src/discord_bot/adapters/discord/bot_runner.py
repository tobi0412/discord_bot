"""discord.py client wiring for the public mention gateway."""

from __future__ import annotations

import logging
from typing import cast

import discord

from discord_bot.adapters.discord.public_mention_gateway import DiscordMessage, PublicMentionGateway

LOGGER = logging.getLogger(__name__)


class StudentMentionDiscordClient(discord.Client):
    """Discord client that forwards message events to PublicMentionGateway."""

    def __init__(
        self,
        *,
        intents: discord.Intents,
        gateway: PublicMentionGateway | None = None,
    ) -> None:
        super().__init__(intents=intents)
        self.gateway = gateway
        # Scaffolding for the outbound edit-target path (issue #33). No producer
        # populates this yet: a future slash/component gateway must register
        # interactions here (e.g. from `on_interaction`). Until then edit-target
        # dispatch fails closed with `interaction_not_found`.
        self._interaction_cache: dict[int, discord.Interaction] = {}

    def get_interaction(self, interaction_id: int) -> discord.Interaction | None:
        """Return a cached interaction for outbound edit delivery."""
        return self._interaction_cache.get(interaction_id)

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


def public_mention_intents() -> discord.Intents:
    """Return Discord intents required by the public mention gateway."""
    intents = discord.Intents.default()
    intents.message_content = True
    intents.members = True
    return intents
