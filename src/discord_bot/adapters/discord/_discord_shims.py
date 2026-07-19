"""Shared low-level helpers for the discord.py adapters.

These are pure, SDK-facing utilities reused by the outbound dispatcher, crisis
thread gateway, and membership reader so the snowflake parsing and the
Discord-exception → reason-token mapping have a single source of truth.
"""

from __future__ import annotations

import discord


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
