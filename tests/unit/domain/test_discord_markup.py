"""Unit tests for Discord markdown helpers."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.domain.discord_markup import (
    discord_timestamp,
    discord_timestamp_full_and_relative,
)


def test_discord_timestamp_emits_unix_style_markup() -> None:
    dt = datetime(2026, 7, 8, 15, 30, tzinfo=UTC)

    assert discord_timestamp(dt, style="R") == "<t:1783524600:R>"
    assert discord_timestamp(dt, style="F") == "<t:1783524600:F>"
    assert discord_timestamp(dt, style="D") == "<t:1783524600:D>"
    assert discord_timestamp(dt, style="f") == "<t:1783524600:f>"


def test_discord_timestamp_treats_naive_as_utc() -> None:
    dt = datetime(2026, 7, 8, 15, 30)

    assert discord_timestamp(dt, style="R") == "<t:1783524600:R>"


def test_discord_timestamp_full_and_relative() -> None:
    dt = datetime(2026, 7, 28, 14, 30, tzinfo=UTC)

    assert discord_timestamp_full_and_relative(dt) == "<t:1785249000:F> (<t:1785249000:R>)"
