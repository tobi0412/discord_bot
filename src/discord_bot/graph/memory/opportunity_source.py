"""Store-backed FollowUpOpportunitySource — A4's opportunity read over LTM close-facts.

Bridge for #128: A4 still depends on the ``FollowUpOpportunitySource`` port; #130
relocates A4 and inlines this search, retiring the port. The 6-day cutoff is applied
Python-side because ``InMemoryStore`` cannot compare ISO-8601 strings via ``$gte``.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from langgraph.store.base import BaseStore

from discord_bot.domain.models import FollowUpOpportunity, SubjectId, UserId
from discord_bot.graph.memory.session_memory import search_all

OPPORTUNITY_LOOKBACK = timedelta(days=6)


class StoreFollowUpOpportunitySource:
    """List a subject's recently-closed sessions from LTM close-facts across all its users."""

    def __init__(self, *, store: BaseStore) -> None:
        self._store = store

    async def list_follow_up_opportunities(
        self, *, subject_id: SubjectId, now: datetime
    ) -> tuple[FollowUpOpportunity, ...]:
        cutoff = (now - OPPORTUNITY_LOOKBACK).isoformat()
        opportunities: list[FollowUpOpportunity] = []
        # LTM namespace is ("ltm", subject, user) — see SessionMemory._ltm_ns.
        for item in await search_all(self._store, ("ltm", str(subject_id))):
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
