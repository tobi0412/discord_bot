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
    """Where an approved fragment would be written — a surface, DM, or channel.

    ``channel_id`` targets one explicit channel for controlled gateway replies
    (e.g. wrong-surface guidance); registered surfaces remain the default for
    all specialist and teacher publishes.
    """

    discord_surface: DiscordSurface | None
    channel_id: str | None = None

    @staticmethod
    def dm() -> PublishTarget:
        return PublishTarget(discord_surface=None)

    @staticmethod
    def surface(value: DiscordSurface) -> PublishTarget:
        return PublishTarget(discord_surface=value)

    @staticmethod
    def channel(channel_id: str) -> PublishTarget:
        return PublishTarget(discord_surface=None, channel_id=channel_id)


@dataclass(frozen=True, slots=True)
class OutboundEmbedField:
    """One embed field in a rich outbound payload."""

    name: str
    value: str


@dataclass(frozen=True, slots=True)
class OutboundEmbed:
    """Embed-like structured content without SDK types."""

    title: str | None = None
    description: str | None = None
    fields: tuple[OutboundEmbedField, ...] = ()
    footer: str | None = None


@dataclass(frozen=True, slots=True)
class OutboundSelectOption:
    """One option in an outbound select menu (label + opaque value)."""

    label: str
    value: str


@dataclass(frozen=True, slots=True)
class OutboundSelectMenu:
    """Select-menu components payload without SDK types.

    Mapped to a ``discord.ui.View`` in the adapter. Select-only for now; button
    rows stay on interaction-local views (config draft / crisis) until needed.
    """

    custom_id: str
    options: tuple[OutboundSelectOption, ...]
    placeholder: str | None = None


@dataclass(frozen=True, slots=True)
class OutboundAttachmentSpec:
    """Attachment metadata for outbound delivery."""

    filename: str
    url: str | None = None


@dataclass(frozen=True, slots=True)
class OutboundEditTarget:
    """Opaque identifiers for editing an interaction's response message.

    v1 targets the component-interaction response path (edit-in-place of the
    message the interaction is attached to), not a post-``defer()`` original
    response. ``message_id`` is reserved for a future message-edit path; v1
    uses ``interaction_id`` only, resolved via the adapter interaction cache.
    """

    interaction_id: str
    message_id: str | None = None


@dataclass(frozen=True, slots=True)
class OutboundDeliveryOptions:
    """Optional rich Discord delivery fields — all opaque domain strings."""

    reply_to_message_id: str | None = None
    embed: OutboundEmbed | None = None
    attachments: tuple[OutboundAttachmentSpec, ...] = ()
    edit_target: OutboundEditTarget | None = None
    components: OutboundSelectMenu | None = None


@dataclass(frozen=True, slots=True)
class OutboundDispatchRequest:
    """One approved fragment ready for delivery."""

    body: str
    assistance_mode: AssistanceMode
    publish_target: PublishTarget
    subject_id: SubjectId | None
    user_id: UserId
    delivery_options: OutboundDeliveryOptions | None = None


@dataclass(frozen=True, slots=True)
class OutboundDispatchDelivered:
    """Fragment was written to the target surface."""

    def delivery_failure_reason(self) -> str | None:
        return None

    def is_unavailable(self) -> bool:
        return False

    def is_delivered(self) -> bool:
        return True


@dataclass(frozen=True, slots=True)
class OutboundDispatchFailed:
    """Delivery failed after policy approval."""

    reason: str

    def delivery_failure_reason(self) -> str | None:
        return self.reason

    def is_unavailable(self) -> bool:
        return False

    def is_delivered(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class OutboundDispatchUnavailable:
    """Dispatcher cannot run; fail closed."""

    def delivery_failure_reason(self) -> str | None:
        return None

    def is_unavailable(self) -> bool:
        return True

    def is_delivered(self) -> bool:
        return False


OutboundDispatchResult = (
    OutboundDispatchDelivered | OutboundDispatchFailed | OutboundDispatchUnavailable
)


class OutboundDispatcher(Protocol):
    """Write approved fragments to Discord and record delivery status."""

    async def dispatch(self, request: OutboundDispatchRequest) -> OutboundDispatchResult:
        """Attempt delivery for one approved fragment."""
