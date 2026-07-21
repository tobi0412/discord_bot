"""Plain unit tests for A4 timing and relevance rules."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from discord_bot.domain.models import (
    FollowUpOpportunity,
    SubjectId,
    UserId,
)
from discord_bot.domain.quiet_hours import in_quiet_hours
from discord_bot.graph.agents.a4_follow_up.predicates import (
    _in_window,
    _relevance_key,
    _select_relevant,
)

NOW = datetime(2026, 7, 8, 15, 0, tzinfo=UTC)
SUBJECT = SubjectId("algebra")


def _opportunity(
    user: str,
    *,
    days_ago: int,
    topic: str | None,
) -> FollowUpOpportunity:
    return FollowUpOpportunity(
        user_id=UserId(user),
        subject_id=SUBJECT,
        topic=topic,
        session_closed_at=NOW - timedelta(days=days_ago),
    )


def test_in_window_includes_two_and_five_day_boundaries() -> None:
    assert _in_window(opportunity=_opportunity("u1", days_ago=2, topic="límites"), now=NOW)
    assert _in_window(opportunity=_opportunity("u1", days_ago=5, topic="límites"), now=NOW)
    assert not _in_window(opportunity=_opportunity("u1", days_ago=1, topic="límites"), now=NOW)
    assert not _in_window(opportunity=_opportunity("u1", days_ago=6, topic="límites"), now=NOW)


def test_in_window_honours_custom_bounds() -> None:
    opportunity = _opportunity("u1", days_ago=0, topic="demo")
    soon = opportunity.session_closed_at + timedelta(minutes=30)
    assert _in_window(
        opportunity=opportunity,
        now=soon,
        min_after_session=timedelta(seconds=30),
        max_after_session=timedelta(hours=1),
    )
    assert not _in_window(
        opportunity=opportunity,
        now=soon,
        min_after_session=timedelta(days=2),
        max_after_session=timedelta(days=5),
    )


def test_select_relevant_prefers_topic_then_recency_per_student() -> None:
    no_topic_recent = _opportunity("u1", days_ago=2, topic=None)
    topic_older = _opportunity("u1", days_ago=4, topic="series")
    other_student = _opportunity("u2", days_ago=3, topic="matrices")

    selected = _select_relevant(
        (no_topic_recent, topic_older, other_student),
        now=NOW,
    )

    assert selected == (topic_older, other_student)
    assert _relevance_key(topic_older) > _relevance_key(no_topic_recent)


def test_quiet_hours_support_same_day_and_overnight_windows() -> None:
    assert in_quiet_hours(now=NOW.replace(hour=3), start=time(2), end=time(10))
    assert not in_quiet_hours(now=NOW.replace(hour=15), start=time(2), end=time(10))
    assert in_quiet_hours(now=NOW.replace(hour=23), start=time(22), end=time(7))
    assert in_quiet_hours(now=NOW.replace(hour=6), start=time(22), end=time(7))
    assert not in_quiet_hours(now=NOW.replace(hour=12), start=time(22), end=time(7))
