"""SQLAlchemy implementation of LtmStore and FollowUpOpportunitySource."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.models import LtmFactRow
from discord_bot.domain.models import FollowUpOpportunity, LtmFact, SubjectId, UserId
from discord_bot.domain.ports.ltm_store import LtmStore

OPPORTUNITY_LOOKBACK = timedelta(days=6)


class SqlAlchemyLtmStore(LtmStore):
    """Persist minimal learning facts; also serves A4 follow-up opportunities."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = asyncio.Lock()

    async def record_fact(self, fact: LtmFact) -> None:
        async with self._lock:
            await asyncio.to_thread(self._record_fact_sync, fact)

    def _record_fact_sync(self, fact: LtmFact) -> None:
        self._session.merge(
            LtmFactRow(
                user_id=str(fact.user_id),
                subject_id=str(fact.subject_id),
                session_closed_at=fact.session_closed_at.isoformat(),
                topic=fact.topic,
            )
        )
        self._session.commit()

    async def latest_topic(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> LtmFact | None:
        async with self._lock:
            return await asyncio.to_thread(self._latest_topic_sync, user_id, subject_id)

    def _latest_topic_sync(self, user_id: UserId, subject_id: SubjectId) -> LtmFact | None:
        row = self._session.scalars(
            select(LtmFactRow)
            .where(
                LtmFactRow.user_id == str(user_id),
                LtmFactRow.subject_id == str(subject_id),
            )
            .order_by(LtmFactRow.session_closed_at.desc())
            .limit(1),
        ).first()
        return None if row is None else _row_to_fact(row)

    async def clear_facts(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        async with self._lock:
            await asyncio.to_thread(self._clear_facts_sync, user_id, subject_id)

    def _clear_facts_sync(self, user_id: UserId, subject_id: SubjectId) -> None:
        rows = self._session.scalars(
            select(LtmFactRow).where(
                LtmFactRow.user_id == str(user_id),
                LtmFactRow.subject_id == str(subject_id),
            ),
        ).all()
        for row in rows:
            self._session.delete(row)
        self._session.commit()

    async def list_follow_up_opportunities(
        self,
        *,
        subject_id: SubjectId,
        now: datetime,
    ) -> tuple[FollowUpOpportunity, ...]:
        async with self._lock:
            return await asyncio.to_thread(self._list_follow_up_opportunities_sync, subject_id, now)

    def _list_follow_up_opportunities_sync(
        self,
        subject_id: SubjectId,
        now: datetime,
    ) -> tuple[FollowUpOpportunity, ...]:
        cutoff = (now - OPPORTUNITY_LOOKBACK).isoformat()
        rows = self._session.scalars(
            select(LtmFactRow).where(
                LtmFactRow.subject_id == str(subject_id),
                LtmFactRow.session_closed_at >= cutoff,
            ),
        ).all()
        return tuple(
            FollowUpOpportunity(
                user_id=UserId(row.user_id),
                subject_id=SubjectId(row.subject_id),
                topic=row.topic,
                session_closed_at=datetime.fromisoformat(row.session_closed_at),
            )
            for row in rows
        )


def _row_to_fact(row: LtmFactRow) -> LtmFact:
    return LtmFact(
        user_id=UserId(row.user_id),
        subject_id=SubjectId(row.subject_id),
        topic=row.topic,
        session_closed_at=datetime.fromisoformat(row.session_closed_at),
    )
