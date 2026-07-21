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


@dataclass(frozen=True, slots=True)
class HostileFeedbackNotice:
    """Anonymized moderation package for hate or personal attacks in feedback."""

    subject_id: SubjectId
    excerpts: tuple[tuple[FeedbackAxis, str], ...]


@dataclass(frozen=True, slots=True)
class HostileFeedbackNotified:
    """Teacher moderation surface received the hostile-feedback notice."""


@dataclass(frozen=True, slots=True)
class HostileFeedbackNotifyFailed:
    """Outbound delivery failed after the entry was already flagged hostile."""

    reason: str


@dataclass(frozen=True, slots=True)
class HostileFeedbackNotifyUnavailable:
    """Dispatcher or escalation path cannot run; notice was not published."""


HostileFeedbackEscalationResult = (
    HostileFeedbackNotified | HostileFeedbackNotifyFailed | HostileFeedbackNotifyUnavailable
)


def feedback_excerpt(*, message: str, excerpt: str) -> str | None:
    """Return a stripped excerpt only if it is a contiguous substring of ``message``.

    Prevents the classifier from inventing text that the student did not write.
    """
    body = excerpt.strip()
    if not body or body not in message:
        return None
    return body


def format_hostile_moderation_notice(
    *,
    excerpts: tuple[tuple[FeedbackAxis, str], ...],
) -> str:
    """Teacher-facing anonymized notice for hostile voluntary feedback."""
    lines = [
        "Moderación: feedback con ataque personal recibido.",
        "Anónimo; no es una evaluación oficial. No se incluye en el resumen ordinario.",
        "",
    ]
    for axis, excerpt in excerpts:
        lines.append(f'{axis.value}: "{excerpt}"')
    return "\n".join(lines)
