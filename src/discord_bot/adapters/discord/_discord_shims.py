"""Shared low-level helpers for the discord.py adapters.

These are pure, SDK-facing utilities reused by the outbound dispatcher, crisis
thread gateway, and membership reader so the snowflake parsing and the
Discord-exception → reason-token mapping have a single source of truth.
"""

from __future__ import annotations

from typing import Protocol, cast

import discord


class DiscordMessageable(Protocol):
    async def send(self, content: str = "", **kwargs: object) -> object:
        """Send a message, optionally with rich Discord kwargs."""


class DiscordUser(Protocol):
    async def create_dm(self) -> object:
        """Return a DM channel for this user."""


def parse_snowflake(raw_value: str) -> int | None:
    """Parse a Discord snowflake string, returning None when it is blank/invalid."""
    if raw_value.strip() == "":
        return None
    try:
        return int(raw_value)
    except ValueError:
        return None


def discord_error_reason(exc: BaseException, *, forbidden: str, not_found: str) -> str:
    """Map a discord.py exception to a stable failure-reason token.

    ``forbidden``/``not_found`` let each caller name those two cases in its own
    vocabulary; the HTTP and unexpected cases share fixed tokens.
    """
    if isinstance(exc, discord.Forbidden):
        return forbidden
    if isinstance(exc, discord.NotFound):
        return not_found
    if isinstance(exc, discord.HTTPException):
        return "discord_http_error"
    return "discord_unexpected_error"


def as_messageable(candidate: object | None) -> DiscordMessageable | None:
    """Narrow an object to DiscordMessageable when it exposes ``send``."""
    if candidate is None or not callable(getattr(candidate, "send", None)):
        return None
    return cast(DiscordMessageable, candidate)


def as_user(candidate: object | None) -> DiscordUser | None:
    """Narrow an object to DiscordUser when it exposes ``create_dm``."""
    if candidate is None or not callable(getattr(candidate, "create_dm", None)):
        return None
    return cast(DiscordUser, candidate)
