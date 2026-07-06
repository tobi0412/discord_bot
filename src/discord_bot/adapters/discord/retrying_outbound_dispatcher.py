"""Outbound dispatcher with bounded send retry and final-outcome observability."""

from __future__ import annotations

import asyncio

from discord_bot.adapters.discord.outbound_dispatcher import (
    DiscordClient,
    DiscordOutboundDispatcher,
    Sleeper,
)
from discord_bot.domain.ports.outbound_delivery_observer import OutboundDeliveryObserver
from discord_bot.domain.ports.outbound_delivery_retry import OutboundDeliveryRetryPolicy
from discord_bot.domain.ports.subject_registry import SubjectRegistry


class RetryingOutboundDispatcher(DiscordOutboundDispatcher):
    """Discord outbound delivery with send-level retry and outcome recording."""

    def __init__(
        self,
        *,
        client: DiscordClient,
        subject_registry: SubjectRegistry,
        retry_policy: OutboundDeliveryRetryPolicy,
        delivery_observer: OutboundDeliveryObserver,
        sleeper: Sleeper | None = None,
    ) -> None:
        super().__init__(
            client=client,
            subject_registry=subject_registry,
            retry_policy=retry_policy,
            delivery_observer=delivery_observer,
            sleeper=sleeper or asyncio.sleep,
        )
