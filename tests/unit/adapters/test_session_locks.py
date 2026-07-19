"""Unit tests for the per-Session shared lock (concurrency-race fix)."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.session_locks import session_lock
from discord_bot.adapters.persistence.sqlalchemy_config_store import SqlAlchemyConfigStore
from discord_bot.adapters.persistence.sqlalchemy_feedback_store import SqlAlchemyFeedbackStore


def test_same_session_returns_one_shared_lock() -> None:
    session = Session(create_engine("sqlite://"))
    assert session_lock(session) is session_lock(session)


def test_distinct_sessions_get_distinct_locks() -> None:
    first = Session(create_engine("sqlite://"))
    second = Session(create_engine("sqlite://"))
    assert session_lock(first) is not session_lock(second)


def test_stores_sharing_a_session_serialize_on_the_same_lock() -> None:
    # Regression: the composition root shares one Session across many stores; each
    # must guard it with the SAME lock so concurrent to_thread calls cannot
    # interleave on the non-thread-safe Session.
    session = Session(create_engine("sqlite://"))
    config = SqlAlchemyConfigStore(session)
    feedback = SqlAlchemyFeedbackStore(session)
    assert config._lock is feedback._lock
    assert config._lock is session_lock(session)
