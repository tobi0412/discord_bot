"""Unit tests for outbound retry eligibility pure rules."""

from __future__ import annotations

from discord_bot.domain.outbound_retry_eligibility import is_transient_http_status


def test_server_errors_are_transient() -> None:
    assert is_transient_http_status(500) is True
    assert is_transient_http_status(503) is True


def test_rate_limit_is_not_transient_at_this_layer() -> None:
    """discord.py already handles 429; double-retrying re-sends into a limit."""
    assert is_transient_http_status(429) is False


def test_client_errors_are_not_transient() -> None:
    assert is_transient_http_status(400) is False
    assert is_transient_http_status(403) is False
    assert is_transient_http_status(404) is False
