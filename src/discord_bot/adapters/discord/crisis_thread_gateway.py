"""Discord adapter for restricted crisis teacher threads."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from io import BytesIO
from typing import Protocol, cast

import discord

from discord_bot.domain.models import (
    CrisisDmHistoryFetched,
    CrisisDmHistoryFetchFailed,
    CrisisDmHistoryFetchResult,
    CrisisDmHistoryFetchUnavailable,
    CrisisDmHistoryMessage,
    CrisisPackage,
    CrisisThreadCreated,
    CrisisThreadCreationResult,
    CrisisThreadDeliveryFailed,
    CrisisThreadDeliveryUnavailable,
    CrisisThreadNotFound,
    CrisisThreadRef,
    CrisisThreadUpdated,
    CrisisThreadUpdateResult,
    CrisisTranscriptExpansion,
    CrisisTranscriptExpansionPublished,
    CrisisTranscriptExpansionPublishFailed,
    CrisisTranscriptExpansionPublishResult,
    CrisisTranscriptExpansionPublishUnavailable,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.crisis_dm_history_reader import CrisisDmHistoryReader
from discord_bot.domain.ports.crisis_thread_gateway import CrisisThreadGateway
from discord_bot.domain.ports.subject_registry import SubjectRegistry


class DiscordMessageable(Protocol):
    async def send(self, content: str = "", **kwargs: object) -> object:
        """Send a message to a Discord channel/thread."""


class DiscordThreadParent(Protocol):
    async def create_thread(self, **kwargs: object) -> object:
        """Create a Discord thread under this channel."""


class DiscordUser(Protocol):
    async def create_dm(self) -> object:
        """Return a DM channel for this user."""


class DiscordHistoryChannel(Protocol):
    def history(self, **kwargs: object) -> AsyncIterator[object]:
        """Return an async iterator of Discord messages."""


class DiscordHistoryAuthor(Protocol):
    id: int
    bot: bool


class DiscordHistoryMessage(Protocol):
    author: DiscordHistoryAuthor
    content: str
    created_at: datetime


class DiscordClient(Protocol):
    def is_ready(self) -> bool:
        """Return whether the client can call Discord."""

    def get_channel(self, channel_id: int) -> object | None:
        """Return a cached channel, if any."""

    async def fetch_channel(self, channel_id: int) -> object | None:
        """Fetch a channel from Discord."""

    def get_user(self, user_id: int) -> object | None:
        """Return a cached user, if any."""

    async def fetch_user(self, user_id: int) -> object | None:
        """Fetch a user from Discord."""


_ThreadLookupResult = (
    DiscordMessageable
    | CrisisThreadNotFound
    | CrisisThreadDeliveryFailed
    | CrisisThreadDeliveryUnavailable
)
_ChannelLookupResult = (
    object | CrisisThreadNotFound | CrisisThreadDeliveryFailed | CrisisThreadDeliveryUnavailable
)


class DiscordCrisisThreadGateway(CrisisThreadGateway, CrisisDmHistoryReader):
    """Discord implementation for crisis thread delivery and DM history fetch."""

    def __init__(
        self,
        *,
        client: DiscordClient,
        subject_registry: SubjectRegistry,
        max_inline_transcript_chars: int = 1900,
    ) -> None:
        self._client = client
        self._subject_registry = subject_registry
        self._max_inline_transcript_chars = max_inline_transcript_chars

    async def create_thread(self, package: CrisisPackage) -> CrisisThreadCreationResult:
        if not self._client.is_ready():
            return CrisisThreadDeliveryUnavailable()
        if package.case_id is None:
            return CrisisThreadDeliveryFailed(reason="crisis_case_id_required")

        channel_result = await self._registered_crisis_channel(package.subject_id)
        if isinstance(channel_result, CrisisThreadDeliveryFailed):
            return channel_result
        if isinstance(channel_result, CrisisThreadDeliveryUnavailable):
            return channel_result

        parent = _as_thread_parent(channel_result)
        if parent is None:
            return CrisisThreadDeliveryFailed(reason="channel_not_threadable")

        try:
            thread_candidate = await parent.create_thread(name=f"crisis-{package.case_id}")
            thread = _as_messageable(thread_candidate)
            if thread is None:
                return CrisisThreadDeliveryFailed(reason="thread_not_sendable")
            await thread.send(_format_package(package))
        except Exception as exc:
            return _thread_failure_from_exception(exc)

        thread_ref = _thread_ref_from_candidate(thread_candidate)
        if thread_ref is None:
            return CrisisThreadDeliveryFailed(reason="thread_id_missing")
        return CrisisThreadCreated(thread_ref=thread_ref)

    async def update_thread(
        self,
        *,
        thread_ref: CrisisThreadRef,
        package: CrisisPackage,
    ) -> CrisisThreadUpdateResult:
        if not self._client.is_ready():
            return CrisisThreadDeliveryUnavailable()

        thread_result = await self._thread(thread_ref)
        if isinstance(thread_result, CrisisThreadNotFound | CrisisThreadDeliveryFailed):
            return thread_result
        if isinstance(thread_result, CrisisThreadDeliveryUnavailable):
            return thread_result

        try:
            await thread_result.send(_format_package(package, title="Crisis case update"))
        except Exception as exc:
            return _thread_failure_from_exception(exc)
        return CrisisThreadUpdated(thread_ref=thread_ref)

    async def publish_transcript_expansion(
        self,
        *,
        thread_ref: CrisisThreadRef,
        expansion: CrisisTranscriptExpansion,
    ) -> CrisisTranscriptExpansionPublishResult:
        if not self._client.is_ready():
            return CrisisTranscriptExpansionPublishUnavailable()

        thread_result = await self._thread(thread_ref)
        if isinstance(thread_result, CrisisThreadNotFound):
            return CrisisTranscriptExpansionPublishFailed(reason="crisis_thread_not_found")
        if isinstance(thread_result, CrisisThreadDeliveryUnavailable):
            return CrisisTranscriptExpansionPublishUnavailable()
        if isinstance(thread_result, CrisisThreadDeliveryFailed):
            return CrisisTranscriptExpansionPublishFailed(reason=thread_result.reason)

        transcript = _format_expansion(expansion)
        try:
            if len(transcript) <= self._max_inline_transcript_chars:
                await thread_result.send(transcript)
            else:
                file = discord.File(
                    BytesIO(transcript.encode("utf-8")),
                    filename=f"crisis-{expansion.case_id}-dm-history.txt",
                )
                await thread_result.send(
                    f"Historial DM adjunto para crisis {expansion.case_id}.",
                    file=file,
                )
        except Exception as exc:
            return _transcript_publish_failure_from_exception(exc)

        return CrisisTranscriptExpansionPublished(message_count=len(expansion.messages))

    async def fetch_dm_history(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> CrisisDmHistoryFetchResult:
        del subject_id
        if not self._client.is_ready():
            return CrisisDmHistoryFetchUnavailable()

        snowflake = _parse_snowflake(str(user_id))
        if snowflake is None:
            return CrisisDmHistoryFetchFailed(reason="invalid_discord_id")

        user_candidate = self._client.get_user(snowflake)
        if user_candidate is None:
            try:
                user_candidate = await self._client.fetch_user(snowflake)
            except Exception as exc:
                return _dm_fetch_failure_from_exception(exc)

        user = _as_user(user_candidate)
        if user is None:
            return CrisisDmHistoryFetchFailed(reason="dm_user_not_found")

        try:
            dm_channel = await user.create_dm()
            history_channel = _as_history_channel(dm_channel)
            if history_channel is None:
                return CrisisDmHistoryFetchFailed(reason="dm_history_unavailable")
            messages = []
            async for message in history_channel.history(limit=None, oldest_first=True):
                messages.append(_history_message_from_discord(message, student_id=snowflake))
        except Exception as exc:
            return _dm_fetch_failure_from_exception(exc)

        return CrisisDmHistoryFetched(messages=tuple(messages))

    async def _registered_crisis_channel(
        self,
        subject_id: SubjectId,
    ) -> object | CrisisThreadDeliveryFailed | CrisisThreadDeliveryUnavailable:
        registration = await self._subject_registry.registration_for_subject(subject_id)
        if registration is None:
            return CrisisThreadDeliveryFailed(reason="subject_registration_missing")

        snowflake = _parse_snowflake(str(registration.teacher_crisis_channel_id))
        if snowflake is None:
            return CrisisThreadDeliveryFailed(reason="invalid_discord_id")

        return await self._channel_by_id(snowflake, not_found_reason="channel_not_found")

    async def _thread(
        self,
        thread_ref: CrisisThreadRef,
    ) -> _ThreadLookupResult:
        snowflake = _parse_snowflake(str(thread_ref))
        if snowflake is None:
            return CrisisThreadDeliveryFailed(reason="invalid_discord_id")
        channel = await self._channel_by_id(snowflake, not_found_reason="crisis_thread_not_found")
        if isinstance(channel, CrisisThreadNotFound | CrisisThreadDeliveryFailed):
            return channel
        if isinstance(channel, CrisisThreadDeliveryUnavailable):
            return channel
        thread = _as_messageable(channel)
        if thread is None:
            return CrisisThreadDeliveryFailed(reason="thread_not_sendable")
        return thread

    async def _channel_by_id(
        self,
        snowflake: int,
        *,
        not_found_reason: str,
    ) -> _ChannelLookupResult:
        channel = self._client.get_channel(snowflake)
        if channel is not None:
            return channel
        try:
            channel = await self._client.fetch_channel(snowflake)
        except discord.NotFound:
            if not_found_reason == "crisis_thread_not_found":
                return CrisisThreadNotFound(thread_ref=CrisisThreadRef(str(snowflake)))
            return CrisisThreadDeliveryFailed(reason=not_found_reason)
        except discord.Forbidden:
            return CrisisThreadDeliveryFailed(reason="discord_permission_denied")
        except discord.HTTPException:
            return CrisisThreadDeliveryFailed(reason="discord_http_error")
        except Exception:
            return CrisisThreadDeliveryFailed(reason="discord_unexpected_error")
        if channel is None:
            if not_found_reason == "crisis_thread_not_found":
                return CrisisThreadNotFound(thread_ref=CrisisThreadRef(str(snowflake)))
            return CrisisThreadDeliveryFailed(reason=not_found_reason)
        return channel


def _format_package(package: CrisisPackage, *, title: str = "Crisis case") -> str:
    return (
        f"{title}: {package.case_id or 'unknown'}\n"
        f"Subject: {package.subject_id}\n"
        f"User: {package.user_id}\n"
        f"Level: {package.crisis_level}\n"
        f"Origin: {package.origin_visibility}\n"
        f"Occurred at: {package.occurred_at.isoformat()}\n\n"
        f"Trigger message:\n{package.trigger_message}\n\n"
        f"Bot support response:\n{package.bot_response or '(not available)'}\n\n"
        f"Current session transcript:\n{package.session_transcript}"
    )


def _format_expansion(expansion: CrisisTranscriptExpansion) -> str:
    header = (
        f"DM history expansion for crisis {expansion.case_id}\n"
        f"Subject: {expansion.subject_id}\n"
        f"User: {expansion.user_id}\n"
        f"Requested by: {expansion.requested_by_user_id}\n"
        f"Requested at: {expansion.requested_at.isoformat()}\n"
    )
    if not expansion.messages:
        return f"{header}\nNo hay mensajes de DM disponibles."
    lines = [
        f"[{message.occurred_at.isoformat()}] {message.author_label}: {message.content}"
        for message in expansion.messages
    ]
    return f"{header}\n" + "\n".join(lines)


def _history_message_from_discord(message: object, *, student_id: int) -> CrisisDmHistoryMessage:
    history_message = cast(DiscordHistoryMessage, message)
    author = history_message.author
    author_id = author.id
    is_bot = author.bot
    if is_bot:
        author_label = "bot"
    elif author_id == student_id:
        author_label = "student"
    else:
        author_label = "participant"
    return CrisisDmHistoryMessage(
        occurred_at=history_message.created_at,
        author_label=author_label,
        content=history_message.content,
    )


def _thread_failure_from_exception(
    exc: BaseException,
) -> CrisisThreadDeliveryFailed:
    if isinstance(exc, discord.Forbidden):
        return CrisisThreadDeliveryFailed(reason="discord_permission_denied")
    if isinstance(exc, discord.NotFound):
        return CrisisThreadDeliveryFailed(reason="discord_not_found")
    if isinstance(exc, discord.HTTPException):
        return CrisisThreadDeliveryFailed(reason="discord_http_error")
    return CrisisThreadDeliveryFailed(reason="discord_unexpected_error")


def _transcript_publish_failure_from_exception(
    exc: BaseException,
) -> CrisisTranscriptExpansionPublishFailed:
    if isinstance(exc, discord.Forbidden):
        return CrisisTranscriptExpansionPublishFailed(reason="discord_permission_denied")
    if isinstance(exc, discord.NotFound):
        return CrisisTranscriptExpansionPublishFailed(reason="discord_not_found")
    if isinstance(exc, discord.HTTPException):
        return CrisisTranscriptExpansionPublishFailed(reason="discord_http_error")
    return CrisisTranscriptExpansionPublishFailed(reason="discord_unexpected_error")


def _dm_fetch_failure_from_exception(
    exc: BaseException,
) -> CrisisDmHistoryFetchFailed:
    if isinstance(exc, discord.Forbidden):
        return CrisisDmHistoryFetchFailed(reason="dm_blocked_or_forbidden")
    if isinstance(exc, discord.NotFound):
        return CrisisDmHistoryFetchFailed(reason="dm_user_not_found")
    if isinstance(exc, discord.HTTPException):
        return CrisisDmHistoryFetchFailed(reason="discord_http_error")
    return CrisisDmHistoryFetchFailed(reason="discord_unexpected_error")


def _parse_snowflake(raw_value: str) -> int | None:
    if raw_value.strip() == "":
        return None
    try:
        return int(raw_value)
    except ValueError:
        return None


def _as_thread_parent(candidate: object | None) -> DiscordThreadParent | None:
    if candidate is None or not callable(getattr(candidate, "create_thread", None)):
        return None
    return cast(DiscordThreadParent, candidate)


def _as_messageable(candidate: object | None) -> DiscordMessageable | None:
    if candidate is None or not callable(getattr(candidate, "send", None)):
        return None
    return cast(DiscordMessageable, candidate)


def _as_user(candidate: object | None) -> DiscordUser | None:
    if candidate is None or not callable(getattr(candidate, "create_dm", None)):
        return None
    return cast(DiscordUser, candidate)


def _as_history_channel(candidate: object | None) -> DiscordHistoryChannel | None:
    if candidate is None or not callable(getattr(candidate, "history", None)):
        return None
    return cast(DiscordHistoryChannel, candidate)


def _thread_ref_from_candidate(candidate: object) -> CrisisThreadRef | None:
    thread_id = getattr(candidate, "id", None)
    if isinstance(thread_id, int):
        return CrisisThreadRef(str(thread_id))
    return None
