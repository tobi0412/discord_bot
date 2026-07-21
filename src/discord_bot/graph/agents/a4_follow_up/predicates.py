"""Pure A4 timing and relevance rules."""

from __future__ import annotations

from datetime import datetime, timedelta

from discord_bot.domain.models import (
    FollowUpOpportunity,
    UserId,
)

MIN_DAYS_AFTER_SESSION = 2
MAX_DAYS_AFTER_SESSION = 5
DEFAULT_MIN_AFTER_SESSION = timedelta(days=MIN_DAYS_AFTER_SESSION)
DEFAULT_MAX_AFTER_SESSION = timedelta(days=MAX_DAYS_AFTER_SESSION)


def _select_relevant(
    opportunities: tuple[FollowUpOpportunity, ...],
    *,
    now: datetime,
    min_after_session: timedelta = DEFAULT_MIN_AFTER_SESSION,
    max_after_session: timedelta = DEFAULT_MAX_AFTER_SESSION,
) -> tuple[FollowUpOpportunity, ...]:
    """Keep one in-window opportunity per student: most recent, topic first."""
    best: dict[UserId, FollowUpOpportunity] = {}
    for opportunity in opportunities:
        if not _in_window(
            opportunity=opportunity,
            now=now,
            min_after_session=min_after_session,
            max_after_session=max_after_session,
        ):
            continue
        current = best.get(opportunity.user_id)
        if current is None or _relevance_key(opportunity) > _relevance_key(current):
            best[opportunity.user_id] = opportunity
    return tuple(best.values())


def _relevance_key(opportunity: FollowUpOpportunity) -> tuple[bool, datetime]:
    """Prefer topic-bearing facts, then the most recently closed session."""
    return (opportunity.topic is not None, opportunity.session_closed_at)


def _in_window(
    *,
    opportunity: FollowUpOpportunity,
    now: datetime,
    min_after_session: timedelta = DEFAULT_MIN_AFTER_SESSION,
    max_after_session: timedelta = DEFAULT_MAX_AFTER_SESSION,
) -> bool:
    """Whether the session closed inside A4's inclusive follow-up window."""
    elapsed = now - opportunity.session_closed_at
    return min_after_session <= elapsed <= max_after_session
