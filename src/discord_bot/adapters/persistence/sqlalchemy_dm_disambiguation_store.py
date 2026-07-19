"""SQLAlchemy implementation of DmDisambiguationStore."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime

from discord_bot.adapters.persistence.models import DmDisambiguationPendingRow
from discord_bot.adapters.persistence.session_scope import AsyncSessionFactory, session_scope
from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.dm_disambiguation_store import DmDisambiguationStore
from discord_bot.domain.turn import DmDisambiguationPending


class SqlAlchemyDmDisambiguationStore(DmDisambiguationStore):
    """Persist short-lived DM disambiguation state in Postgres/SQLAlchemy."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._now = now or (lambda: datetime.now(UTC))

    async def load_pending(self, *, user_id: UserId) -> DmDisambiguationPending | None:
        async with session_scope(self._session_factory) as session:
            row = await session.get(DmDisambiguationPendingRow, str(user_id))
            if row is None:
                return None
            pending = _row_to_pending(row)
            if pending.expires_at <= self._now():
                await session.delete(row)
                return None
            return pending

    async def save_pending(self, pending: DmDisambiguationPending) -> None:
        async with session_scope(self._session_factory) as session:
            await session.merge(_pending_to_row(pending))

    async def clear_pending(self, *, user_id: UserId) -> None:
        async with session_scope(self._session_factory) as session:
            row = await session.get(DmDisambiguationPendingRow, str(user_id))
            if row is not None:
                await session.delete(row)


def _pending_to_row(pending: DmDisambiguationPending) -> DmDisambiguationPendingRow:
    return DmDisambiguationPendingRow(
        user_id=str(pending.user_id),
        original_message=pending.original_message,
        candidate_subject_ids=json.dumps([str(item) for item in pending.candidate_subject_ids]),
        expires_at=pending.expires_at,
    )


def _row_to_pending(row: DmDisambiguationPendingRow) -> DmDisambiguationPending:
    raw_subject_ids = json.loads(row.candidate_subject_ids)
    if not isinstance(raw_subject_ids, list):
        raw_subject_ids = []
    return DmDisambiguationPending(
        user_id=UserId(row.user_id),
        original_message=row.original_message,
        candidate_subject_ids=tuple(
            SubjectId(item) for item in raw_subject_ids if isinstance(item, str)
        ),
        expires_at=row.expires_at,
    )
