"""Outbound dispatcher port — the only path to Discord writes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from discord_bot.domain.models import (
    AssistanceMode,
    DiscordSurface,
    SubjectId,
    UserId,
)


@dataclass(frozen=True, slots=True)
class PublishTarget:
    """Where an approved fragment would be written — a guild surface or DM."""

    discord_surface: DiscordSurface | None

    @staticmethod
    def dm() -> PublishTarget:
        return PublishTarget(discord_surface=None)

    @staticmethod
    def surface(value: DiscordSurface) -> PublishTarget:
        return PublishTarget(discord_surface=value)


@dataclass(frozen=True, slots=True)
class OutboundDispatchRequest:
    """One approved fragment ready for delivery."""

    body: str
    assistance_mode: AssistanceMode
    publish_target: PublishTarget
    subject_id: SubjectId | None
    user_id: UserId


@dataclass(frozen=True, slots=True)
class OutboundDispatchDelivered:
    """Fragment was written to the target surface."""


@dataclass(frozen=True, slots=True)
class OutboundDispatchFailed:
    """Delivery failed after policy approval."""

    reason: str


@dataclass(frozen=True, slots=True)
class OutboundDispatchUnavailable:
    """Dispatcher cannot run; fail closed."""


OutboundDispatchResult = (
    OutboundDispatchDelivered | OutboundDispatchFailed | OutboundDispatchUnavailable
)


class OutboundDispatcher(Protocol):
    """Write approved fragments to Discord and record delivery status."""

    async def dispatch(self, request: OutboundDispatchRequest) -> OutboundDispatchResult:
        """Attempt delivery for one approved fragment."""
