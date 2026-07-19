"""Feedback Store port — anonymized voluntary feedback by subject."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from discord_bot.domain.feedback import (
    FeedbackAxis,
    FeedbackEntry,
)
from discord_bot.domain.models import SubjectId


@dataclass(frozen=True, slots=True)
class FeedbackEntryStored:
    """Entry persisted with an adapter-assigned id."""

    entry: FeedbackEntry


@dataclass(frozen=True, slots=True)
class FeedbackWriteUnavailable:
    """The feedback store could not run; nothing was stored."""


FeedbackWriteResult = FeedbackEntryStored | FeedbackWriteUnavailable


class FeedbackStore(Protocol):
    """Store only voluntary feedback; never identity, never inferred activity."""

    async def add_entry(
        self,
        *,
        subject_id: SubjectId,
        axis: FeedbackAxis,
        body: str,
        hostile: bool,
    ) -> FeedbackWriteResult:
        """Persist one anonymized feedback entry."""

    async def list_entries(
        self,
        *,
        subject_id: SubjectId,
        since: datetime,
    ) -> tuple[FeedbackEntry, ...]:
        """Return the subject's entries created at or after ``since``, oldest first."""
