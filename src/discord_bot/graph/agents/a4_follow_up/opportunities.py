"""A4 opportunity read over recently closed LTM session facts."""

from __future__ import annotations

from datetime import datetime, timedelta

from langgraph.store.base import BaseStore

from discord_bot.domain.models import (
    FollowUpOpportunity,
    SubjectId,
    UserId,
)
from discord_bot.graph.memory.session_memory import search_all

OPPORTUNITY_LOOKBACK = timedelta(days=6)
FOLLOWED_UP_FIELD = "followed_up_at"


async def list_follow_up_opportunities(
    store: BaseStore,
    *,
    subject_id: SubjectId,
    now: datetime,
    lookback: timedelta = OPPORTUNITY_LOOKBACK,
) -> tuple[FollowUpOpportunity, ...]:
    """Return recent, not-yet-followed-up close-facts for one subject."""
    cutoff = (now - lookback).isoformat()
    opportunities: list[FollowUpOpportunity] = []
    for item in await search_all(store, ("ltm", str(subject_id))):
        if item.value.get(FOLLOWED_UP_FIELD):
            continue
        closed_iso = str(item.value.get("session_closed_at", ""))
        if not closed_iso or closed_iso < cutoff:
            continue
        opportunities.append(
            FollowUpOpportunity(
                user_id=UserId(item.namespace[-1]),
                subject_id=subject_id,
                topic=item.value.get("topic"),
                session_closed_at=datetime.fromisoformat(closed_iso),
            )
        )
    return tuple(opportunities)


async def mark_followed_up(
    store: BaseStore,
    *,
    subject_id: SubjectId,
    user_id: UserId,
    session_closed_at: datetime,
    at: datetime,
) -> None:
    """Stamp the close-fact(s) at ``session_closed_at`` as followed up.

    Matches by the stored ``session_closed_at`` value (not the Store key, which
    differs between production and fakes), preserving ``topic``/``origin_visibility``
    so the tutor's continuity read is untouched. Idempotent: already-stamped facts
    are left alone.
    """
    target_iso = session_closed_at.isoformat()
    for item in await search_all(store, ("ltm", str(subject_id), str(user_id))):
        if str(item.value.get("session_closed_at", "")) != target_iso:
            continue
        if item.value.get(FOLLOWED_UP_FIELD):
            continue
        await store.aput(
            item.namespace,
            item.key,
            {**item.value, FOLLOWED_UP_FIELD: at.isoformat()},
        )
