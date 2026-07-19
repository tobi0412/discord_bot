"""Pure A4 timing and relevance rules."""

from __future__ import annotations

from datetime import datetime, time, timedelta

from discord_bot.domain.models import (
    FollowUpOpportunity,
    UserId,
)

MIN_DAYS_AFTER_SESSION = 2
MAX_DAYS_AFTER_SESSION = 5


def _select_relevant(
    opportunities: tuple[FollowUpOpportunity, ...],
    *,
    now: datetime,
) -> tuple[FollowUpOpportunity, ...]:
    """Keep one in-window opportunity per student: most recent, topic first."""
    best: dict[UserId, FollowUpOpportunity] = {}
    for opportunity in opportunities:
        if not _in_window(opportunity=opportunity, now=now):
            continue
        current = best.get(opportunity.user_id)
        if current is None or _relevance_key(opportunity) > _relevance_key(current):
            best[opportunity.user_id] = opportunity
    return tuple(best.values())


def _relevance_key(opportunity: FollowUpOpportunity) -> tuple[bool, datetime]:
    """Prefer topic-bearing facts, then the most recently closed session."""
    return (opportunity.topic is not None, opportunity.session_closed_at)


def _in_window(*, opportunity: FollowUpOpportunity, now: datetime) -> bool:
    """Whether the session closed inside A4's inclusive 2–5 day window."""
    elapsed = now - opportunity.session_closed_at
    return (
        timedelta(days=MIN_DAYS_AFTER_SESSION) <= elapsed <= timedelta(days=MAX_DAYS_AFTER_SESSION)
    )


def _in_quiet_hours(*, now: datetime, start: time, end: time) -> bool:
    """Whether local wall-clock time falls in a same-day or overnight quiet window."""
    current = now.timetz().replace(tzinfo=None)
    if start <= end:
        return start <= current < end
    return current >= start or current < end
