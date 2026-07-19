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
