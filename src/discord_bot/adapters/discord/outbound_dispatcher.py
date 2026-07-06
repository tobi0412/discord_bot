"""Discord implementation of the OutboundDispatcher port."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Protocol, cast

import discord

from discord_bot.domain.models import DiscordSurface, SubjectRegistration
from discord_bot.domain.ports.outbound_delivery_observer import OutboundDeliveryObserver
from discord_bot.domain.ports.outbound_delivery_retry import OutboundDeliveryRetryPolicy
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchResult,
    OutboundDispatchUnavailable,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry

Sleeper = Callable[[float], Awaitable[None]]


class DiscordMessageable(Protocol):
    async def send(self, content: str) -> object:
        """Send a plain-text message."""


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


class DiscordUser(Protocol):
    async def create_dm(self) -> object:
        """Return a DM channel for this user."""


_SURFACE_CHANNEL_ATTRIBUTES: Mapping[DiscordSurface, str] = {
    DiscordSurface.STUDENT_PUBLIC: "student_public_channel_id",
    DiscordSurface.TEACHER_MATERIAL: "teacher_material_channel_id",
    DiscordSurface.TEACHER_DIGEST: "teacher_digest_channel_id",
    DiscordSurface.TEACHER_CRISIS: "teacher_crisis_channel_id",
}


class DiscordOutboundDispatcher(OutboundDispatcher):
    """Plain-text Discord writer for approved outbound fragments."""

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

        snowflake = _parse_snowflake(channel_id)
        if snowflake is None:
            return OutboundDispatchFailed(reason="invalid_discord_id"), 0

        channel = self._client.get_channel(snowflake)
        if channel is None:
            try:
                channel = await self._client.fetch_channel(snowflake)
            except discord.NotFound:
                return OutboundDispatchFailed(reason="channel_not_found"), 0
        messageable = _as_messageable(channel)
        if messageable is None:
            return OutboundDispatchFailed(reason="channel_not_sendable"), 0

        return await self._send_with_retry(messageable, request.body)

    async def _dispatch_dm(
        self,
        request: OutboundDispatchRequest,
    ) -> tuple[OutboundDispatchResult, int]:
        snowflake = _parse_snowflake(str(request.user_id).strip())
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

        user = _as_user(user_candidate)
        if user is None:
            return OutboundDispatchFailed(reason="dm_user_not_found"), 0

        try:
            dm_channel = await user.create_dm()
        except discord.Forbidden:
            return OutboundDispatchFailed(reason="dm_blocked_or_forbidden"), 0
        except discord.NotFound:
            return OutboundDispatchFailed(reason="discord_not_found"), 0

        messageable = _as_messageable(dm_channel)
        if messageable is None:
            return OutboundDispatchFailed(reason="channel_not_sendable"), 0

        return await self._send_with_retry(
            messageable,
            request.body,
            forbidden_reason="dm_blocked_or_forbidden",
        )

    async def _send_with_retry(
        self,
        messageable: DiscordMessageable,
        body: str,
        *,
        forbidden_reason: str = "discord_permission_denied",
    ) -> tuple[OutboundDispatchResult, int]:
        max_attempts = 1 if self._retry_policy is None else self._retry_policy.max_attempts

        for attempt_index in range(max_attempts):
            try:
                await messageable.send(body)
            except Exception as exc:
                failure = _failure_from_send_exception(exc, forbidden_reason)
                if self._retry_policy is None or not _should_retry_send(exc, self._retry_policy):
                    return failure, attempt_index + 1
                if attempt_index + 1 >= max_attempts:
                    return failure, max_attempts
            else:
                return OutboundDispatchDelivered(), attempt_index + 1

            await self._sleeper(self._retry_policy.backoff_seconds(attempt_index))

        raise RuntimeError("unreachable retry loop exit")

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


def _failure_from_send_exception(
    exc: BaseException,
    forbidden_reason: str,
) -> OutboundDispatchFailed:
    if isinstance(exc, discord.Forbidden):
        return OutboundDispatchFailed(reason=forbidden_reason)
    if isinstance(exc, discord.NotFound):
        return OutboundDispatchFailed(reason="discord_not_found")
    if isinstance(exc, discord.HTTPException):
        return OutboundDispatchFailed(reason="discord_http_error")
    return OutboundDispatchFailed(reason="discord_unexpected_error")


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


def _parse_snowflake(raw_value: str) -> int | None:
    if raw_value == "":
        return None
    try:
        return int(raw_value)
    except ValueError:
        return None


def _as_messageable(candidate: object | None) -> DiscordMessageable | None:
    if candidate is None or not callable(getattr(candidate, "send", None)):
        return None
    return cast(DiscordMessageable, candidate)


def _as_user(candidate: object | None) -> DiscordUser | None:
    if candidate is None or not callable(getattr(candidate, "create_dm", None)):
        return None
    return cast(DiscordUser, candidate)
