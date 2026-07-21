"""Discord adapter for restricted crisis teacher threads."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from io import BytesIO
from typing import Protocol, cast

import discord

from discord_bot.adapters.discord._discord_shims import (
    DiscordMessageable,
    as_messageable,
    as_user,
    discord_error_reason,
    parse_snowflake,
)
from discord_bot.adapters.discord.crisis_thread_buttons import build_crisis_thread_view
from discord_bot.domain.crisis import (
    CrisisDmHistoryFetched,
    CrisisDmHistoryFetchResult,
    CrisisDmHistoryMessage,
    CrisisPackage,
    CrisisThreadCreated,
    CrisisThreadCreationResult,
    CrisisThreadNotFound,
    CrisisThreadUpdated,
    CrisisThreadUpdateResult,
    CrisisTranscriptExpansion,
    CrisisTranscriptExpansionPublished,
    CrisisTranscriptExpansionPublishResult,
    GatewayFailed,
    GatewayUnavailable,
    format_crisis_case_closed_notice,
)
from discord_bot.domain.discord_markup import (
    discord_timestamp,
    discord_timestamp_full_and_relative,
)
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisThreadRef,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.crisis_dm_history_reader import CrisisDmHistoryReader
from discord_bot.domain.ports.crisis_thread_gateway import CrisisThreadGateway
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.subject import SubjectRegistration


class DiscordThreadParent(Protocol):
    async def create_thread(self, **kwargs: object) -> object:
        """Create a Discord thread under this channel."""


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


_ThreadLookupResult = DiscordMessageable | CrisisThreadNotFound | GatewayFailed | GatewayUnavailable
_ChannelLookupResult = object | CrisisThreadNotFound | GatewayFailed | GatewayUnavailable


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
            return GatewayUnavailable()
        if package.case_id is None:
            return GatewayFailed(reason="crisis_case_id_required")

        channel_result = await self._registered_crisis_channel(package.subject_id)
        if isinstance(channel_result, GatewayFailed | GatewayUnavailable):
            return channel_result

        registration = await self._subject_registry.registration_for_subject(package.subject_id)
        if registration is None:
            return GatewayFailed(reason="subject_registration_missing")

        parent = _as_thread_parent(channel_result)
        if parent is None:
            return GatewayFailed(reason="channel_not_threadable")

        try:
            thread_candidate = await parent.create_thread(name=f"crisis-{package.case_id}")
            thread = as_messageable(thread_candidate)
            if thread is None:
                return GatewayFailed(reason="thread_not_sendable")
            student_line = await _student_identity_line(
                guild=getattr(channel_result, "guild", None),
                user_id=package.user_id,
            )
            body = _format_package(
                package,
                student_line=student_line,
                staff_alert=_staff_alert_prefix(registration),
            )
            await thread.send(
                body,
                view=build_crisis_thread_view(case_id=str(package.case_id)),
                allowed_mentions=discord.AllowedMentions(users=True, roles=True),
            )
        except Exception as exc:
            return _gateway_failure_from_exception(
                exc, forbidden="discord_permission_denied", not_found="discord_not_found"
            )

        thread_ref = _thread_ref_from_candidate(thread_candidate)
        if thread_ref is None:
            return GatewayFailed(reason="thread_id_missing")
        return CrisisThreadCreated(thread_ref=thread_ref)

    async def update_thread(
        self,
        *,
        thread_ref: CrisisThreadRef,
        package: CrisisPackage,
    ) -> CrisisThreadUpdateResult:
        if not self._client.is_ready():
            return GatewayUnavailable()

        thread_result = await self._thread(thread_ref)
        if isinstance(thread_result, CrisisThreadNotFound | GatewayFailed | GatewayUnavailable):
            return thread_result

        registration = await self._subject_registry.registration_for_subject(package.subject_id)
        student_line = None
        if registration is not None:
            channel_result = await self._registered_crisis_channel(package.subject_id)
            guild = (
                None
                if isinstance(channel_result, GatewayFailed | GatewayUnavailable)
                else getattr(channel_result, "guild", None)
            )
            student_line = await _student_identity_line(
                guild=guild,
                user_id=package.user_id,
            )

        try:
            await thread_result.send(
                _format_package(
                    package,
                    title="Crisis case update",
                    student_line=student_line,
                ),
                allowed_mentions=discord.AllowedMentions(users=True, roles=True),
            )
        except Exception as exc:
            return _gateway_failure_from_exception(
                exc, forbidden="discord_permission_denied", not_found="discord_not_found"
            )
        return CrisisThreadUpdated(thread_ref=thread_ref)

    async def publish_case_closed_notice(
        self,
        *,
        thread_ref: CrisisThreadRef,
        case_id: CrisisCaseId,
        closed_by_user_id: UserId,
        safety_hold_until: datetime,
    ) -> CrisisThreadUpdateResult:
        if not self._client.is_ready():
            return GatewayUnavailable()

        thread_result = await self._thread(thread_ref)
        if isinstance(thread_result, CrisisThreadNotFound | GatewayFailed | GatewayUnavailable):
            return thread_result

        body = format_crisis_case_closed_notice(
            case_id=case_id,
            closed_by_user_id=closed_by_user_id,
            safety_hold_until=safety_hold_until,
        )
        try:
            await thread_result.send(
                body,
                allowed_mentions=discord.AllowedMentions(users=True),
            )
        except Exception as exc:
            return _gateway_failure_from_exception(
                exc, forbidden="discord_permission_denied", not_found="discord_not_found"
            )
        return CrisisThreadUpdated(thread_ref=thread_ref)

    async def publish_transcript_expansion(
        self,
        *,
        thread_ref: CrisisThreadRef,
        expansion: CrisisTranscriptExpansion,
    ) -> CrisisTranscriptExpansionPublishResult:
        if not self._client.is_ready():
            return GatewayUnavailable()

        thread_result = await self._thread(thread_ref)
        if isinstance(thread_result, CrisisThreadNotFound):
            return GatewayFailed(reason="crisis_thread_not_found")
        if isinstance(thread_result, GatewayFailed | GatewayUnavailable):
            return thread_result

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
            return _gateway_failure_from_exception(
                exc, forbidden="discord_permission_denied", not_found="discord_not_found"
            )

        return CrisisTranscriptExpansionPublished(message_count=len(expansion.messages))

    async def fetch_dm_history(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> CrisisDmHistoryFetchResult:
        del subject_id
        if not self._client.is_ready():
            return GatewayUnavailable()

        snowflake = parse_snowflake(str(user_id))
        if snowflake is None:
            return GatewayFailed(reason="invalid_discord_id")

        user_candidate = self._client.get_user(snowflake)
        if user_candidate is None:
            try:
                user_candidate = await self._client.fetch_user(snowflake)
            except Exception as exc:
                return _gateway_failure_from_exception(
                    exc, forbidden="dm_blocked_or_forbidden", not_found="dm_user_not_found"
                )

        user = as_user(user_candidate)
        if user is None:
            return GatewayFailed(reason="dm_user_not_found")

        try:
            dm_channel = await user.create_dm()
            history_channel = _as_history_channel(dm_channel)
            if history_channel is None:
                return GatewayFailed(reason="dm_history_unavailable")
            messages = []
            async for message in history_channel.history(limit=None, oldest_first=True):
                messages.append(_history_message_from_discord(message, student_id=snowflake))
        except Exception as exc:
            return _gateway_failure_from_exception(
                exc, forbidden="dm_blocked_or_forbidden", not_found="dm_user_not_found"
            )

        return CrisisDmHistoryFetched(messages=tuple(messages))

    async def _registered_crisis_channel(
        self,
        subject_id: SubjectId,
    ) -> object | GatewayFailed | GatewayUnavailable:
        registration = await self._subject_registry.registration_for_subject(subject_id)
        if registration is None:
            return GatewayFailed(reason="subject_registration_missing")

        snowflake = parse_snowflake(str(registration.teacher_crisis_channel_id))
        if snowflake is None:
            return GatewayFailed(reason="invalid_discord_id")

        return await self._channel_by_id(snowflake, not_found_reason="channel_not_found")

    async def _thread(
        self,
        thread_ref: CrisisThreadRef,
    ) -> _ThreadLookupResult:
        snowflake = parse_snowflake(str(thread_ref))
        if snowflake is None:
            return GatewayFailed(reason="invalid_discord_id")
        channel = await self._channel_by_id(snowflake, not_found_reason="crisis_thread_not_found")
        if isinstance(channel, CrisisThreadNotFound | GatewayFailed | GatewayUnavailable):
            return channel
        thread = as_messageable(channel)
        if thread is None:
            return GatewayFailed(reason="thread_not_sendable")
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
            return GatewayFailed(reason=not_found_reason)
        except discord.Forbidden:
            return GatewayFailed(reason="discord_permission_denied")
        except discord.HTTPException:
            return GatewayFailed(reason="discord_http_error")
        except Exception:
            return GatewayFailed(reason="discord_unexpected_error")
        if channel is None:
            if not_found_reason == "crisis_thread_not_found":
                return CrisisThreadNotFound(thread_ref=CrisisThreadRef(str(snowflake)))
            return GatewayFailed(reason=not_found_reason)
        return channel


def _format_package(
    package: CrisisPackage,
    *,
    title: str = "Crisis case",
    student_line: str | None = None,
    staff_alert: str | None = None,
) -> str:
    user_line = student_line or f"Estudiante: <@{package.user_id}> — ID: {package.user_id}"
    sections = [
        *([staff_alert] if staff_alert else []),
        f"{title}: {package.case_id or 'unknown'}",
        f"Subject: {package.subject_id}",
        user_line,
        f"Level: {package.crisis_level}",
        f"Origin: {package.origin_visibility}",
        f"Occurred at: {discord_timestamp_full_and_relative(package.occurred_at)}",
        "",
        f"Trigger message:\n{package.trigger_message}",
        "",
        f"Bot support response:\n{package.bot_response or '(not available)'}",
        "",
        f"Current session transcript:\n{package.session_transcript}",
    ]
    return "\n".join(sections)


def _staff_alert_prefix(registration: SubjectRegistration) -> str:
    return (
        f"<@&{registration.teacher_role_id}> "
        f"<@&{registration.assistant_role_id}> "
        "— **Nuevo caso de crisis**"
    )


async def _student_identity_line(
    *,
    guild: object | None,
    user_id: UserId,
) -> str:
    mention = f"<@{user_id}>"
    snowflake = parse_snowflake(str(user_id))
    label = await _guild_member_label(guild=guild, user_id=snowflake)
    if label is None:
        return f"Estudiante: {mention} — ID: {user_id} (no encontrado en el servidor)"
    return f"Estudiante: {mention} ({label}) — ID: {user_id}"


async def _guild_member_label(*, guild: object | None, user_id: int | None) -> str | None:
    if guild is None or user_id is None:
        return None
    get_member = getattr(guild, "get_member", None)
    fetch_member = getattr(guild, "fetch_member", None)
    if not callable(get_member) or not callable(fetch_member):
        return None
    member = get_member(user_id)
    if member is None:
        try:
            member = await fetch_member(user_id)
        except Exception:
            return None
    nick = getattr(member, "nick", None)
    if isinstance(nick, str) and nick.strip():
        return nick
    global_name = getattr(member, "global_name", None)
    if isinstance(global_name, str) and global_name.strip():
        return global_name
    name = getattr(member, "name", None)
    if isinstance(name, str) and name.strip():
        return name
    return None


def _format_expansion(expansion: CrisisTranscriptExpansion) -> str:
    header = (
        f"DM history expansion for crisis {expansion.case_id}\n"
        f"Subject: {expansion.subject_id}\n"
        f"Estudiante: <@{expansion.user_id}> — ID: {expansion.user_id}\n"
        f"Solicitado por: <@{expansion.requested_by_user_id}> "
        f"— ID: {expansion.requested_by_user_id}\n"
        f"Requested at: {discord_timestamp_full_and_relative(expansion.requested_at)}\n"
    )
    if not expansion.messages:
        return f"{header}\nNo hay mensajes de DM disponibles."
    lines = [
        f"[{discord_timestamp(message.occurred_at, style='f')}] "
        f"{message.author_label}: {message.content}"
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


def _gateway_failure_from_exception(
    exc: BaseException,
    *,
    forbidden: str,
    not_found: str,
) -> GatewayFailed:
    return GatewayFailed(reason=discord_error_reason(exc, forbidden=forbidden, not_found=not_found))


def _as_thread_parent(candidate: object | None) -> DiscordThreadParent | None:
    if candidate is None or not callable(getattr(candidate, "create_thread", None)):
        return None
    return cast(DiscordThreadParent, candidate)


def _as_history_channel(candidate: object | None) -> DiscordHistoryChannel | None:
    if candidate is None or not callable(getattr(candidate, "history", None)):
        return None
    return cast(DiscordHistoryChannel, candidate)


def _thread_ref_from_candidate(candidate: object) -> CrisisThreadRef | None:
    thread_id = getattr(candidate, "id", None)
    if isinstance(thread_id, int):
        return CrisisThreadRef(str(thread_id))
    return None
