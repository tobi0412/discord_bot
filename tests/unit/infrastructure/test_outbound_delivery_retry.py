"""Unit tests for outbound delivery retry policy."""

from __future__ import annotations

from discord_bot.infrastructure.outbound_delivery_retry import BoundedOutboundDeliveryRetryPolicy


def test_transient_http_statuses_include_server_errors() -> None:
    policy = BoundedOutboundDeliveryRetryPolicy()

    assert policy.is_transient_http_status(500) is True
    assert policy.is_transient_http_status(503) is True


def test_rate_limit_is_not_retried_at_this_layer() -> None:
    """discord.py already handles 429; double-retrying re-sends into a limit."""
    policy = BoundedOutboundDeliveryRetryPolicy()

    assert policy.is_transient_http_status(429) is False


def test_permanent_http_statuses_exclude_client_errors() -> None:
    policy = BoundedOutboundDeliveryRetryPolicy()

    assert policy.is_transient_http_status(400) is False
    assert policy.is_transient_http_status(403) is False
    assert policy.is_transient_http_status(404) is False


def test_default_backoff_schedule() -> None:
    policy = BoundedOutboundDeliveryRetryPolicy()

    assert policy.max_attempts == 3
    assert policy.backoff_seconds(0) == 0.5
    assert policy.backoff_seconds(1) == 1.0
    assert policy.backoff_seconds(2) == 2.0
