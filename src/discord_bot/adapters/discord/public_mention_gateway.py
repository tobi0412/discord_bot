"""Discord public @mention gateway for student turns."""

from __future__ import annotations

import re
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from discord_bot.domain.models import (
    ChannelMetadata,
    DiscordSurface,
    GuildId,
    OriginVisibility,
    ParticipantRole,
    Resolved,
    SubjectRegistration,
    TurnContext,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.ports.subject_router import SubjectRouter, SubjectRouterRequest


class PublicMentionTurnHandler(Protocol):
    """Callable that runs the application turn from a Discord inbound event."""

    async def __call__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> object:
        """Run the student turn for one accepted public mention."""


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


class DiscordMessage(Protocol):
    """Discord message shape used by the gateway."""

    content: str
    guild: DiscordGuild | None
    channel: DiscordTypingChannel
    author: DiscordAuthor
    mentions: Sequence[DiscordMention]


class PublicMentionGateway:
    """Accept public @mentions and hand sanitized turns to the application."""

    def __init__(
        self,
        *,
        subject_router: SubjectRouter,
        subject_registry: SubjectRegistry,
        turn_handler: PublicMentionTurnHandler,
    ) -> None:
        self._subject_router = subject_router
        self._subject_registry = subject_registry
        self._turn_handler = turn_handler

    async def handle_message(self, *, message: DiscordMessage, bot_user_id: str) -> bool:
        """Run a student turn for one accepted message, returning whether it was handled."""
        if message.author.bot:
            return False

        normalized_bot_user_id = str(bot_user_id)
        if not _mentions_bot(message.mentions, normalized_bot_user_id):
            return False

        guild = message.guild
        if guild is None:
            return False

        guild_id = GuildId(str(guild.id))
        resolution = await self._subject_router.resolve(
            SubjectRouterRequest(
                user_id=UserId(str(message.author.id)),
                guild_id=guild_id,
            )
        )
        if not isinstance(resolution, Resolved):
            return False

        registration = await self._subject_registry.registration_for_subject(
            resolution.subject_id,
        )
        if registration is None:
            return False

        channel_id = str(message.channel.id)
        if channel_id != str(registration.student_public_channel_id):
            return False

        sanitized_message = _strip_bot_mention(
            message.content,
            bot_user_id=normalized_bot_user_id,
        )
        if sanitized_message == "":
            return False

        turn_context = TurnContext(
            subject_id=resolution.subject_id,
            user_id=UserId(str(message.author.id)),
            message=sanitized_message,
            origin_visibility=OriginVisibility.PUBLIC,
            role=_participant_role(author=message.author, registration=registration),
            channel=ChannelMetadata(
                discord_surface=DiscordSurface.STUDENT_PUBLIC,
                channel_id=channel_id,
                guild_id=guild_id,
            ),
            validated_code=None,
            stm=None,
        )

        async with message.channel.typing():
            await self._turn_handler(
                turn_context=turn_context,
                publish_target=PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC),
                content_origin_visibility=OriginVisibility.PUBLIC,
            )
        return True


def _mentions_bot(mentions: Sequence[DiscordMention], bot_user_id: str) -> bool:
    return any(str(mention.id) == bot_user_id for mention in mentions)


def _strip_bot_mention(content: str, *, bot_user_id: str) -> str:
    pattern = re.compile(rf"<@!?{re.escape(bot_user_id)}>")
    return pattern.sub("", content).strip()


def _participant_role(
    *,
    author: DiscordAuthor,
    registration: SubjectRegistration,
) -> ParticipantRole:
    role_ids = {str(role.id) for role in author.roles}
    if str(registration.teacher_role_id) in role_ids:
        return ParticipantRole.TEACHER
    if str(registration.assistant_role_id) in role_ids:
        return ParticipantRole.ASSISTANT
    if str(registration.student_role_id) in role_ids:
        return ParticipantRole.STUDENT
    return ParticipantRole.UNKNOWN
