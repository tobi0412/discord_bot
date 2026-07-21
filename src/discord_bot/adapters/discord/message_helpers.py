"""Shared Discord message / attachment helpers for guild and DM ingress paths."""

from __future__ import annotations

import re
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from discord_bot.domain.models import OriginVisibility
from discord_bot.domain.ports.input_extractor import (
    InputExtractionCompleted,
    InputExtractionResult,
    StudentCodeAttachment,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.turn import (
    InputExtractionRejected,
    TurnContext,
    ValidatedCode,
)


class StudentTurnHandler(Protocol):
    """Callable that runs student_turn from a Discord inbound event."""

    async def __call__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> object:
        """Run student_turn for one accepted inbound student message."""


class DiscordMention(Protocol):
    """Mentioned Discord user shape used by the gateway."""

    id: object


class DiscordRole(Protocol):
    """Discord role shape used by the gateway."""

    id: object


class DiscordAuthor(Protocol):
    """Discord message author shape used by the gateway."""

    id: object
    bot: bool
    roles: Sequence[DiscordRole]


class DiscordGuild(Protocol):
    """Discord guild shape used by the gateway."""

    id: object


class DiscordTypingChannel(Protocol):
    """Discord channel shape used by the gateway."""

    id: object

    def typing(self) -> AbstractAsyncContextManager[None]:
        """Return a typing indicator context manager."""


class DiscordAttachment(Protocol):
    """Discord attachment shape used by the gateway."""

    filename: str
    size: int

    async def read(self) -> bytes:
        """Download the attachment bytes."""


class DiscordMessage(Protocol):
    """Discord message shape used by the gateway."""

    id: object
    content: str
    guild: DiscordGuild | None
    channel: DiscordTypingChannel
    author: DiscordAuthor
    mentions: Sequence[DiscordMention]


def first_attachment(message: DiscordMessage) -> DiscordAttachment | None:
    attachments: Sequence[DiscordAttachment] | None = getattr(message, "attachments", None)
    if not attachments:
        return None
    return attachments[0]


def student_code_attachments(message: DiscordMessage) -> tuple[StudentCodeAttachment, ...]:
    attachments: Sequence[DiscordAttachment] | None = getattr(message, "attachments", None)
    if not attachments:
        return ()
    return tuple(
        StudentCodeAttachment(
            filename=attachment.filename,
            size=attachment.size,
            read=attachment.read,
        )
        for attachment in attachments
    )


def turn_input_fields(
    extraction: InputExtractionResult,
) -> tuple[ValidatedCode | None, InputExtractionRejected | None]:
    if isinstance(extraction, InputExtractionCompleted):
        return extraction.validated_code, None
    return None, extraction


def mentions_bot(mentions: Sequence[DiscordMention], bot_user_id: str) -> bool:
    return any(str(mention.id) == bot_user_id for mention in mentions)


def strip_bot_mention(content: str, *, bot_user_id: str) -> str:
    pattern = re.compile(rf"<@!?{re.escape(bot_user_id)}>")
    return pattern.sub("", content).strip()
