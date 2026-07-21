"""Discord-facing markdown helpers (no discord SDK)."""

from __future__ import annotations

from datetime import UTC, date, datetime


def discord_timestamp(dt: datetime | date, style: str = "R") -> str:
    """Return Discord dynamic timestamp markup for a datetime or date.

    Dates are treated as midnight UTC. Naive datetimes are treated as UTC.
    """
    if isinstance(dt, datetime):
        aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    else:
        aware = datetime(dt.year, dt.month, dt.day, tzinfo=UTC)
    return f"<t:{int(aware.timestamp())}:{style}>"


def discord_timestamp_full_and_relative(dt: datetime) -> str:
    """Full date/time plus relative form, e.g. ``<t:…:F> (<t:…:R>)``."""
    return f"{discord_timestamp(dt, style='F')} ({discord_timestamp(dt, style='R')})"
