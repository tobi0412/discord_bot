"""SQLAlchemy implementation of FeedbackStore."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.models import FeedbackEntryRow
from discord_bot.adapters.persistence.session_locks import session_lock
from discord_bot.domain.feedback import (
    FeedbackAxis,
    FeedbackEntry,
)
from discord_bot.domain.models import (
    FeedbackEntryId,
    SubjectId,
)
from discord_bot.domain.ports.feedback_store import (
    FeedbackEntryStored,
    FeedbackStore,
    FeedbackWriteResult,
    FeedbackWriteUnavailable,
)

logger = logging.getLogger(__name__)


class SqlAlchemyFeedbackStore(FeedbackStore):
    """Anonymized feedback persistence partitioned by subject_id."""

    def __init__(
        self,
        session: Session,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._session = session
        self._now = now or (lambda: datetime.now(UTC))
        self._lock = session_lock(session)

    async def add_entry(
        self,
        *,
        subject_id: SubjectId,
        axis: FeedbackAxis,
        body: str,
        hostile: bool,
    ) -> FeedbackWriteResult:
        async with self._lock:
            return await asyncio.to_thread(
                self._add_entry_sync,
                subject_id=subject_id,
                axis=axis,
                body=body,
                hostile=hostile,
            )

    def _add_entry_sync(
        self,
        *,
        subject_id: SubjectId,
        axis: FeedbackAxis,
        body: str,
        hostile: bool,
    ) -> FeedbackWriteResult:
        entry = FeedbackEntry(
            entry_id=FeedbackEntryId(uuid.uuid4().hex[:12]),
            subject_id=subject_id,
            axis=axis,
            body=body,
            hostile=hostile,
            created_at=self._now(),
        )
        try:
            self._session.add(
                FeedbackEntryRow(
                    entry_id=str(entry.entry_id),
                    subject_id=str(entry.subject_id),
                    axis=entry.axis.value,
                    body=entry.body,
                    hostile=entry.hostile,
                    created_at=entry.created_at.isoformat(),
                )
            )
            self._session.commit()
        except SQLAlchemyError:
            logger.exception("feedback entry write failed")
            self._session.rollback()
            return FeedbackWriteUnavailable()
        return FeedbackEntryStored(entry=entry)

    async def list_entries(
        self,
        *,
        subject_id: SubjectId,
        since: datetime,
    ) -> tuple[FeedbackEntry, ...]:
        async with self._lock:
            return await asyncio.to_thread(
                self._list_entries_sync, subject_id=subject_id, since=since
            )

    def _list_entries_sync(
        self,
        *,
        subject_id: SubjectId,
        since: datetime,
    ) -> tuple[FeedbackEntry, ...]:
        rows = self._session.scalars(
            select(FeedbackEntryRow)
            .where(FeedbackEntryRow.subject_id == str(subject_id))
            .order_by(FeedbackEntryRow.created_at),
        ).all()
        entries = tuple(_row_to_entry(row) for row in rows)
        return tuple(entry for entry in entries if entry.created_at >= since)


def _row_to_entry(row: FeedbackEntryRow) -> FeedbackEntry:
    return FeedbackEntry(
        entry_id=FeedbackEntryId(row.entry_id),
        subject_id=SubjectId(row.subject_id),
        axis=FeedbackAxis(row.axis),
        body=row.body,
        hostile=row.hostile,
        created_at=datetime.fromisoformat(row.created_at),
    )
