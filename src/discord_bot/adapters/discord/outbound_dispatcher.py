"""Discord implementation of the OutboundDispatcher port."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, cast

import discord

from discord_bot.domain.models import DiscordSurface, SubjectRegistration
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchResult,
    OutboundDispatchUnavailable,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry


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
    ) -> None:
        self._client = client
        self._subject_registry = subject_registry

    async def dispatch(self, request: OutboundDispatchRequest) -> OutboundDispatchResult:
        if not self._client.is_ready():
            return OutboundDispatchUnavailable()
        try:
            if request.publish_target.discord_surface is None:
                return await self._dispatch_dm(request)
            if request.subject_id is None:
                return OutboundDispatchFailed(reason="subject_id_required")
            return await self._dispatch_surface(request)
        except discord.Forbidden:
            return OutboundDispatchFailed(reason="discord_permission_denied")
        except discord.NotFound:
            return OutboundDispatchFailed(reason="discord_not_found")
        except discord.HTTPException:
            return OutboundDispatchFailed(reason="discord_http_error")
        except Exception:
            return OutboundDispatchFailed(reason="discord_unexpected_error")

    async def _dispatch_surface(
        self,
        request: OutboundDispatchRequest,
    ) -> OutboundDispatchResult:
        if request.subject_id is None:
            return OutboundDispatchFailed(reason="subject_id_required")

        registration = await self._subject_registry.registration_for_subject(request.subject_id)
        if registration is None:
            return OutboundDispatchFailed(reason="subject_registration_missing")

        channel_id = _surface_channel_id(registration, request)
        if channel_id is None:
            return OutboundDispatchFailed(reason="surface_channel_missing")

        snowflake = _parse_snowflake(channel_id)
        if snowflake is None:
            return OutboundDispatchFailed(reason="invalid_discord_id")

        channel = self._client.get_channel(snowflake)
        if channel is None:
            try:
                channel = await self._client.fetch_channel(snowflake)
            except discord.NotFound:
                return OutboundDispatchFailed(reason="channel_not_found")
        messageable = _as_messageable(channel)
        if messageable is None:
            return OutboundDispatchFailed(reason="channel_not_sendable")

        await messageable.send(request.body)
        return OutboundDispatchDelivered()

    async def _dispatch_dm(
        self,
        request: OutboundDispatchRequest,
    ) -> OutboundDispatchResult:
        snowflake = _parse_snowflake(str(request.user_id).strip())
        if snowflake is None:
            return OutboundDispatchFailed(reason="invalid_discord_id")

        user_candidate = self._client.get_user(snowflake)
        if user_candidate is None:
            try:
                user_candidate = await self._client.fetch_user(snowflake)
            except discord.NotFound:
                return OutboundDispatchFailed(reason="dm_user_not_found")
            except discord.Forbidden:
                return OutboundDispatchFailed(reason="dm_blocked_or_forbidden")

        user = _as_user(user_candidate)
        if user is None:
            return OutboundDispatchFailed(reason="dm_user_not_found")

        try:
            dm_channel = await user.create_dm()
            messageable = _as_messageable(dm_channel)
            if messageable is None:
                return OutboundDispatchFailed(reason="channel_not_sendable")
            await messageable.send(request.body)
        except discord.Forbidden:
            return OutboundDispatchFailed(reason="dm_blocked_or_forbidden")
        except discord.NotFound:
            return OutboundDispatchFailed(reason="discord_not_found")

        return OutboundDispatchDelivered()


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
