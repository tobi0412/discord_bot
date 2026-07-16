"""Unit tests for the pure session-reuse resolver."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from discord_bot.domain.session_resolver import (
    DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    SessionOpen,
    SessionReuse,
    resolve_session,
)

_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)


def test_no_pointer_opens_a_new_session() -> None:
    decision = resolve_session(session_token=None, last_turn_at=None, now=_NOW)
    assert isinstance(decision, SessionOpen)


def test_pointer_without_last_turn_opens() -> None:
    decision = resolve_session(session_token="tok", last_turn_at=None, now=_NOW)
    assert isinstance(decision, SessionOpen)


def test_within_window_reuses_the_token() -> None:
    last = _NOW - timedelta(minutes=29, seconds=59)
    decision = resolve_session(session_token="tok", last_turn_at=last, now=_NOW)
    assert decision == SessionReuse(session_token="tok")


def test_exactly_at_timeout_closes() -> None:
    last = _NOW - DEFAULT_SESSION_INACTIVITY_TIMEOUT
    decision = resolve_session(session_token="tok", last_turn_at=last, now=_NOW)
    assert isinstance(decision, SessionOpen)


def test_past_timeout_closes() -> None:
    last = _NOW - timedelta(hours=2)
    decision = resolve_session(session_token="tok", last_turn_at=last, now=_NOW)
    assert isinstance(decision, SessionOpen)


def test_custom_timeout_is_honored() -> None:
    last = _NOW - timedelta(minutes=5)
    decision = resolve_session(
        session_token="tok", last_turn_at=last, now=_NOW, timeout=timedelta(minutes=1)
    )
    assert isinstance(decision, SessionOpen)
