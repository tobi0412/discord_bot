"""Discord implementation of the OutboundDispatcher port."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Protocol, cast

import discord

from discord_bot.adapters.discord._discord_shims import (
    DiscordMessageable,
    as_messageable,
    as_user,
    discord_error_reason,
    parse_snowflake,
)
from discord_bot.adapters.discord.discord_message_split import split_discord_content
from discord_bot.domain.models import DiscordSurface
from discord_bot.domain.ports.outbound_delivery_observer import OutboundDeliveryObserver
from discord_bot.domain.ports.outbound_delivery_retry import OutboundDeliveryRetryPolicy
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDeliveryOptions,
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchResult,
    OutboundDispatchUnavailable,
    OutboundEmbed,
    OutboundSelectMenu,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.subject import SubjectRegistration

Sleeper = Callable[[float], Awaitable[None]]


class DiscordInteractionEditor(Protocol):
    async def edit_message(
        self,
        *,
        content: str,
        embed: discord.Embed | None = None,
    ) -> object:
        """Edit a deferred interaction response message."""


class DiscordClient(Protocol):
    def is_ready(self) -> bool:
        """Return whether the client can deliver messages."""

    def get_channel(self, channel_id: int) -> object | None:
        """Return a cached channel, when present."""

    async def fetch_channel(self, channel_id: int) -> object | None:
        """Fetch a channel from Discord."""

    def get_user(self, user_id: int) -> object | None:
        """Return a cached user, when present."""

    async def fetch_user(self, user_id: int) -> object | None:
        """Fetch a user from Discord."""

    def get_interaction(self, interaction_id: int) -> object | None:
        """Return a cached interaction for edit delivery, when present."""


_SURFACE_CHANNEL_ATTRIBUTES: Mapping[DiscordSurface, str] = {
    DiscordSurface.STUDENT_PUBLIC: "student_public_channel_id",
    DiscordSurface.TEACHER_MATERIAL: "teacher_material_channel_id",
    DiscordSurface.TEACHER_DIGEST: "teacher_digest_channel_id",
    DiscordSurface.TEACHER_CRISIS: "teacher_crisis_channel_id",
}


class DiscordOutboundDispatcher(OutboundDispatcher):
    """Discord writer for approved outbound fragments."""

    def __init__(
        self,
        *,
        client: DiscordClient,
        subject_registry: SubjectRegistry,
        retry_policy: OutboundDeliveryRetryPolicy | None = None,
        delivery_observer: OutboundDeliveryObserver | None = None,
        sleeper: Sleeper | None = None,
    ) -> None:
        self._client = client
        self._subject_registry = subject_registry
        self._retry_policy = retry_policy
        self._delivery_observer = delivery_observer
        self._sleeper = sleeper or asyncio.sleep

    async def dispatch(self, request: OutboundDispatchRequest) -> OutboundDispatchResult:
        if not self._client.is_ready():
            unavailable = OutboundDispatchUnavailable()
            self._record_final_outcome(request, unavailable, attempts=0)
            return unavailable

        result, attempts = await self._execute_dispatch(request)
        self._record_final_outcome(request, result, attempts=attempts)
        return result

    async def _execute_dispatch(
        self,
        request: OutboundDispatchRequest,
    ) -> tuple[OutboundDispatchResult, int]:
        try:
            delivery_options = request.delivery_options
            if delivery_options is not None:
                unsupported = _unsupported_delivery_reason(delivery_options)
                if unsupported is not None:
                    return OutboundDispatchFailed(reason=unsupported), 0
                if delivery_options.edit_target is not None:
                    return await self._edit_with_retry(
                        request,
                        forbidden_reason=_forbidden_reason_for_target(request),
                    )

            if request.publish_target.channel_id is not None:
                return await self._dispatch_channel(request)
            if request.publish_target.discord_surface is None:
                return await self._dispatch_dm(request)
            if request.subject_id is None:
                return OutboundDispatchFailed(reason="subject_id_required"), 0
            return await self._dispatch_surface(request)
        except discord.Forbidden:
            return OutboundDispatchFailed(reason="discord_permission_denied"), 0
        except discord.NotFound:
            return OutboundDispatchFailed(reason="discord_not_found"), 0
        except discord.HTTPException:
            return OutboundDispatchFailed(reason="discord_http_error"), 0
        except Exception:
            return OutboundDispatchFailed(reason="discord_unexpected_error"), 0

    async def _dispatch_channel(
        self,
        request: OutboundDispatchRequest,
    ) -> tuple[OutboundDispatchResult, int]:
        snowflake = parse_snowflake(request.publish_target.channel_id or "")
        if snowflake is None:
            return OutboundDispatchFailed(reason="invalid_discord_id"), 0

        return await self._resolve_and_deliver(
            snowflake,
            request,
            forbidden_reason="discord_permission_denied",
        )

    async def _dispatch_surface(
        self,
        request: OutboundDispatchRequest,
    ) -> tuple[OutboundDispatchResult, int]:
        if request.subject_id is None:
            return OutboundDispatchFailed(reason="subject_id_required"), 0

        registration = await self._subject_registry.registration_for_subject(request.subject_id)
        if registration is None:
            return OutboundDispatchFailed(reason="subject_registration_missing"), 0

        channel_id = _surface_channel_id(registration, request)
        if channel_id is None:
            return OutboundDispatchFailed(reason="surface_channel_missing"), 0

        snowflake = parse_snowflake(channel_id)
        if snowflake is None:
            return OutboundDispatchFailed(reason="invalid_discord_id"), 0

        return await self._resolve_and_deliver(
            snowflake,
            request,
            forbidden_reason="discord_permission_denied",
        )

    async def _resolve_and_deliver(
        self,
        snowflake: int,
        request: OutboundDispatchRequest,
        *,
        forbidden_reason: str,
    ) -> tuple[OutboundDispatchResult, int]:
        channel = self._client.get_channel(snowflake)
        if channel is None:
            try:
                channel = await self._client.fetch_channel(snowflake)
            except discord.NotFound:
                return OutboundDispatchFailed(reason="channel_not_found"), 0
        messageable = as_messageable(channel)
        if messageable is None:
            return OutboundDispatchFailed(reason="channel_not_sendable"), 0

        return await self._deliver_with_retry(
            messageable,
            request,
            channel_id=snowflake,
            forbidden_reason=forbidden_reason,
        )

    async def _dispatch_dm(
        self,
        request: OutboundDispatchRequest,
    ) -> tuple[OutboundDispatchResult, int]:
        snowflake = parse_snowflake(str(request.user_id).strip())
        if snowflake is None:
            return OutboundDispatchFailed(reason="invalid_discord_id"), 0

        user_candidate = self._client.get_user(snowflake)
        if user_candidate is None:
            try:
                user_candidate = await self._client.fetch_user(snowflake)
            except discord.NotFound:
                return OutboundDispatchFailed(reason="dm_user_not_found"), 0
            except discord.Forbidden:
                return OutboundDispatchFailed(reason="dm_blocked_or_forbidden"), 0

        user = as_user(user_candidate)
        if user is None:
            return OutboundDispatchFailed(reason="dm_user_not_found"), 0

        try:
            dm_channel = await user.create_dm()
        except discord.Forbidden:
            return OutboundDispatchFailed(reason="dm_blocked_or_forbidden"), 0
        except discord.NotFound:
            return OutboundDispatchFailed(reason="discord_not_found"), 0

        messageable = as_messageable(dm_channel)
        if messageable is None:
            return OutboundDispatchFailed(reason="channel_not_sendable"), 0

        return await self._deliver_with_retry(
            messageable,
            request,
            channel_id=_channel_id_from_messageable(dm_channel),
            forbidden_reason="dm_blocked_or_forbidden",
        )

    async def _deliver_with_retry(
        self,
        messageable: DiscordMessageable,
        request: OutboundDispatchRequest,
        *,
        channel_id: int | None,
        forbidden_reason: str,
    ) -> tuple[OutboundDispatchResult, int]:
        send_kwargs = _build_send_kwargs(request.delivery_options, channel_id=channel_id)

        chunks = split_discord_content(request.body)
        total_attempts = 0
        for index, chunk in enumerate(chunks):
            chunk_kwargs = _chunk_send_kwargs(send_kwargs, first_chunk=index == 0)
            result, attempts = await self._attempt_with_retry(
                _make_send_callable(messageable, chunk, chunk_kwargs),
                forbidden_reason=forbidden_reason,
            )
            total_attempts += attempts
            if isinstance(result, OutboundDispatchDelivered):
                continue
            if index == 0 and "reference" in chunk_kwargs:
                # Soft-degrade: a bad/missing reply target must not block the publish.
                send_kwargs = {
                    key: value for key, value in send_kwargs.items() if key != "reference"
                }
                stripped_kwargs = {
                    key: value for key, value in chunk_kwargs.items() if key != "reference"
                }
                result, retry_attempts = await self._attempt_with_retry(
                    _make_send_callable(messageable, chunk, stripped_kwargs),
                    forbidden_reason=forbidden_reason,
                )
                total_attempts += retry_attempts
                if isinstance(result, OutboundDispatchDelivered):
                    continue
            return result, total_attempts
        return OutboundDispatchDelivered(), total_attempts

    async def _edit_with_retry(
        self,
        request: OutboundDispatchRequest,
        *,
        forbidden_reason: str,
    ) -> tuple[OutboundDispatchResult, int]:
        delivery_options = request.delivery_options
        if delivery_options is None or delivery_options.edit_target is None:
            return OutboundDispatchFailed(reason="edit_target_missing"), 0

        edit_target = delivery_options.edit_target
        interaction_id = parse_snowflake(edit_target.interaction_id)
        if interaction_id is None:
            return OutboundDispatchFailed(reason="invalid_edit_target"), 0

        interaction = self._client.get_interaction(interaction_id)
        if interaction is None:
            return OutboundDispatchFailed(reason="interaction_not_found"), 0

        editor = _as_interaction_editor(interaction)
        if editor is None:
            return OutboundDispatchFailed(reason="interaction_not_editable"), 0

        embed = _map_embed(delivery_options.embed)
        return await self._attempt_with_retry(
            lambda: editor.edit_message(content=request.body, embed=embed),
            forbidden_reason=forbidden_reason,
        )

    async def _attempt_with_retry(
        self,
        attempt: Callable[[], Awaitable[object]],
        *,
        forbidden_reason: str,
    ) -> tuple[OutboundDispatchResult, int]:
        max_attempts = 1 if self._retry_policy is None else self._retry_policy.max_attempts
        last_failure = OutboundDispatchFailed(reason="discord_unexpected_error")

        for attempt_index in range(max_attempts):
            try:
                await attempt()
            except Exception as exc:
                last_failure = _failure_from_send_exception(exc, forbidden_reason)
                if (
                    self._retry_policy is not None
                    and _should_retry_send(exc, self._retry_policy)
                    and attempt_index + 1 < max_attempts
                ):
                    await self._sleeper(self._retry_policy.backoff_seconds(attempt_index))
                    continue
                return last_failure, attempt_index + 1
            else:
                return OutboundDispatchDelivered(), attempt_index + 1

        return last_failure, max_attempts

    def _record_final_outcome(
        self,
        request: OutboundDispatchRequest,
        result: OutboundDispatchResult,
        *,
        attempts: int,
    ) -> None:
        if self._delivery_observer is None:
            return
        self._delivery_observer.record_final_outcome(
            request,
            result,
            attempts=attempts,
        )


def _chunk_send_kwargs(
    send_kwargs: dict[str, object],
    *,
    first_chunk: bool,
) -> dict[str, object]:
    if first_chunk:
        return send_kwargs
    return {}


def _make_send_callable(
    messageable: DiscordMessageable,
    content: str,
    send_kwargs: dict[str, object],
) -> Callable[[], Awaitable[object]]:
    async def _send() -> object:
        return await messageable.send(content, **send_kwargs)

    return _send


def _unsupported_delivery_reason(delivery_options: OutboundDeliveryOptions) -> str | None:
    if delivery_options.attachments:
        return "attachments_not_supported"
    return None


def _forbidden_reason_for_target(request: OutboundDispatchRequest) -> str:
    if request.publish_target.discord_surface is None:
        return "dm_blocked_or_forbidden"
    return "discord_permission_denied"


def _build_send_kwargs(
    delivery_options: OutboundDeliveryOptions | None,
    *,
    channel_id: int | None,
) -> dict[str, object]:
    if delivery_options is None:
        return {}

    send_kwargs: dict[str, object] = {}

    if delivery_options.reply_to_message_id is not None:
        reply_id = parse_snowflake(delivery_options.reply_to_message_id)
        # Soft-degrade invalid / unusable reply targets: publish without a reference.
        if reply_id is not None and channel_id is not None:
            send_kwargs["reference"] = discord.MessageReference(
                message_id=reply_id,
                channel_id=channel_id,
            )

    embed = _map_embed(delivery_options.embed)
    if embed is not None:
        send_kwargs["embed"] = embed

    view = _map_select_menu(delivery_options.components)
    if view is not None:
        send_kwargs["view"] = view

    return send_kwargs


def _map_embed(embed: OutboundEmbed | None) -> discord.Embed | None:
    if embed is None:
        return None

    discord_embed = discord.Embed(
        title=embed.title,
        description=embed.description,
    )
    for field in embed.fields:
        discord_embed.add_field(name=field.name, value=field.value)
    if embed.footer is not None:
        discord_embed.set_footer(text=embed.footer)
    return discord_embed


_SELECT_LABEL_MAX = 100
_SELECT_VALUE_MAX = 100
_SELECT_OPTIONS_MAX = 25


def _map_select_menu(menu: OutboundSelectMenu | None) -> discord.ui.View | None:
    if menu is None or not menu.options:
        return None

    view = discord.ui.View(timeout=None)
    view.add_item(
        discord.ui.Select(
            custom_id=menu.custom_id,
            placeholder=menu.placeholder,
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label=option.label[:_SELECT_LABEL_MAX],
                    value=option.value[:_SELECT_VALUE_MAX],
                )
                for option in menu.options[:_SELECT_OPTIONS_MAX]
            ],
        )
    )
    return view


def _failure_from_send_exception(
    exc: BaseException,
    forbidden_reason: str,
) -> OutboundDispatchFailed:
    return OutboundDispatchFailed(
        reason=discord_error_reason(exc, forbidden=forbidden_reason, not_found="discord_not_found")
    )


def _should_retry_send(
    exc: BaseException,
    retry_policy: OutboundDeliveryRetryPolicy,
) -> bool:
    if isinstance(exc, discord.HTTPException):
        return retry_policy.is_transient_http_status(exc.status)
    return isinstance(exc, (ConnectionError, TimeoutError, OSError))


def _surface_channel_id(
    registration: SubjectRegistration,
    request: OutboundDispatchRequest,
) -> str | None:
    surface = request.publish_target.discord_surface
    if surface is None:
        return None
    attribute = _SURFACE_CHANNEL_ATTRIBUTES[surface]
    channel_id = str(getattr(registration, attribute)).strip()
    if channel_id == "":
        return None
    return channel_id


def _as_interaction_editor(candidate: object | None) -> DiscordInteractionEditor | None:
    if candidate is None:
        return None
    response = getattr(candidate, "response", None)
    if response is None or not callable(getattr(response, "edit_message", None)):
        return None
    return cast(DiscordInteractionEditor, response)


def _channel_id_from_messageable(candidate: object) -> int | None:
    channel_id = getattr(candidate, "id", None)
    if isinstance(channel_id, int):
        return channel_id
    return None
