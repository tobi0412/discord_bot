"""In-memory FeedbackStore fake for tests."""

from __future__ import annotations

from datetime import UTC, datetime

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
    FeedbackWriteResult,
    FeedbackWriteUnavailable,
)


class FakeFeedbackStore:
    """Anonymized feedback storage partitioned by subject_id."""

    def __init__(
        self,
        *,
        unavailable: bool = False,
        now: datetime = datetime(2026, 7, 8, 12, 0, tzinfo=UTC),
    ) -> None:
        self._unavailable = unavailable
        self._now = now
        self._counter = 0
        self.entries: list[FeedbackEntry] = []

    async def add_entry(
        self,
        *,
        subject_id: SubjectId,
        axis: FeedbackAxis,
        body: str,
        hostile: bool,
    ) -> FeedbackWriteResult:
        if self._unavailable:
            return FeedbackWriteUnavailable()
        self._counter += 1
        entry = FeedbackEntry(
            entry_id=FeedbackEntryId(f"fb-{self._counter}"),
            subject_id=subject_id,
            axis=axis,
            body=body,
            hostile=hostile,
            created_at=self._now,
        )
        self.entries.append(entry)
        return FeedbackEntryStored(entry=entry)

    async def list_entries(
        self,
        *,
        subject_id: SubjectId,
        since: datetime,
    ) -> tuple[FeedbackEntry, ...]:
        return tuple(
            entry
            for entry in self.entries
            if entry.subject_id == subject_id and entry.created_at >= since
        )
