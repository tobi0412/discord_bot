"""Guild provisioning port for dynamic subject onboarding."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import GuildId
from discord_bot.domain.subject import GuildProvisioningResult


class GuildProvisioningGateway(Protocol):
    """Discover or create Discord resources required for one subject guild."""

    async def provision_guild(self, guild_id: GuildId) -> GuildProvisioningResult:
        """Return complete guild infrastructure or a safe blocked result."""
