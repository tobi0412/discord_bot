"""Voluntary anonymized feedback domain types."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from discord_bot.domain.models import FeedbackEntryId, SubjectId


class FeedbackAxis(StrEnum):
    CURSADA = "cursada"
    MATERIAL = "material"
    ASISTENTE = "asistente"
    NOT_FEEDBACK = "not_feedback"


FEEDBACK_STORAGE_AXES: tuple[FeedbackAxis, ...] = (
    FeedbackAxis.CURSADA,
    FeedbackAxis.MATERIAL,
    FeedbackAxis.ASISTENTE,
)


@dataclass(frozen=True, slots=True)
class FeedbackEntry:
    """One anonymized voluntary feedback entry; no student identity stored."""

    entry_id: FeedbackEntryId
    subject_id: SubjectId
    axis: FeedbackAxis
    body: str
    hostile: bool
    created_at: datetime


def feedback_excerpt(*, message: str, excerpt: str) -> str | None:
    """Return a stripped excerpt only if it is a contiguous substring of ``message``.

    Prevents the classifier from inventing text that the student did not write.
    """
    body = excerpt.strip()
    if not body or body not in message:
        return None
    return body
