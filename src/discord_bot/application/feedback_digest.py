"""Feedback digest builder — teacher-facing aggregate, not official evaluation."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from discord_bot.domain.discord_markup import discord_timestamp
from discord_bot.domain.feedback import (
    FEEDBACK_STORAGE_AXES,
    FeedbackEntry,
)
from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.feedback_store import FeedbackStore

DEFAULT_DIGEST_WINDOW = timedelta(days=7)
MAX_QUOTES_PER_AXIS = 3

EMPTY_DIGEST_LINE = "Sin feedback voluntario en el período."


class FeedbackDigestService:
    """Aggregate anonymized feedback by axis for the teacher digest surface."""

    def __init__(
        self,
        *,
        feedback_store: FeedbackStore,
        now: Callable[[], datetime] | None = None,
        window: timedelta = DEFAULT_DIGEST_WINDOW,
    ) -> None:
        self._feedback_store = feedback_store
        self._now = now or (lambda: datetime.now(UTC))
        self._window = window

    async def build(self, *, subject_id: SubjectId) -> str:
        now = self._now()
        since = now - self._window
        entries = await self._feedback_store.list_entries(subject_id=subject_id, since=since)
        return _digest_body(entries=entries, since=since, now=now)


def _digest_body(
    *,
    entries: tuple[FeedbackEntry, ...],
    since: datetime,
    now: datetime,
) -> str:
    visible = [entry for entry in entries if not entry.hostile]
    hostile_count = len(entries) - len(visible)

    lines = [
        "Resumen de feedback voluntario "
        f"({discord_timestamp(since.date(), style='D')} a "
        f"{discord_timestamp(now.date(), style='D')}). "
        "Anónimo; no es una evaluación oficial."
    ]
    if not visible:
        lines.append(EMPTY_DIGEST_LINE)
    for axis in FEEDBACK_STORAGE_AXES:
        axis_entries = [entry for entry in visible if entry.axis is axis]
        lines.append(f"\n{axis.value} (N={len(axis_entries)})")
        for entry in axis_entries[-MAX_QUOTES_PER_AXIS:]:
            lines.append(f'- "{entry.body}"')
    if hostile_count:
        plural = "mensajes" if hostile_count > 1 else "mensaje"
        lines.append(
            f"\nModeración: {hostile_count} {plural} con ataques personales "
            "excluidos del resumen y derivados a la autoridad configurada."
        )
    return "\n".join(lines)
