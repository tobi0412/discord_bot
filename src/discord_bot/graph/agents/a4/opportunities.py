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


async def list_follow_up_opportunities(
    store: BaseStore,
    *,
    subject_id: SubjectId,
    now: datetime,
) -> tuple[FollowUpOpportunity, ...]:
    """Return recent close-facts for one subject across all student namespaces."""
    cutoff = (now - OPPORTUNITY_LOOKBACK).isoformat()
    opportunities: list[FollowUpOpportunity] = []
    for item in await search_all(store, ("ltm", str(subject_id))):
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
