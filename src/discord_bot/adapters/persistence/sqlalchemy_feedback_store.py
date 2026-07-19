"""SQLAlchemy implementation of FeedbackStore."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from discord_bot.adapters.persistence.models import FeedbackEntryRow
from discord_bot.adapters.persistence.session_scope import AsyncSessionFactory, session_scope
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
        session_factory: AsyncSessionFactory,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._now = now or (lambda: datetime.now(UTC))

    async def add_entry(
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
            async with session_scope(self._session_factory) as session:
                session.add(
                    FeedbackEntryRow(
                        entry_id=str(entry.entry_id),
                        subject_id=str(entry.subject_id),
                        axis=entry.axis.value,
                        body=entry.body,
                        hostile=entry.hostile,
                        created_at=entry.created_at,
                    )
                )
                return FeedbackEntryStored(entry=entry)
        except SQLAlchemyError:
            logger.exception("feedback entry write failed")
            return FeedbackWriteUnavailable()

    async def list_entries(
        self,
        *,
        subject_id: SubjectId,
        since: datetime,
    ) -> tuple[FeedbackEntry, ...]:
        async with session_scope(self._session_factory) as session:
            result = await session.scalars(
                select(FeedbackEntryRow)
                .where(
                    FeedbackEntryRow.subject_id == str(subject_id),
                    FeedbackEntryRow.created_at >= since,
                )
                .order_by(FeedbackEntryRow.created_at),
            )
            return tuple(_row_to_entry(row) for row in result.all())


def _row_to_entry(row: FeedbackEntryRow) -> FeedbackEntry:
    return FeedbackEntry(
        entry_id=FeedbackEntryId(row.entry_id),
        subject_id=SubjectId(row.subject_id),
        axis=FeedbackAxis(row.axis),
        body=row.body,
        hostile=row.hostile,
        created_at=row.created_at,
    )
