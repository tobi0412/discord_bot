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
from discord_bot.domain.ports.digest_builder import DigestPayload
from discord_bot.domain.ports.feedback_store import FeedbackStore
from discord_bot.domain.ports.outbound_dispatcher import OutboundEmbed, OutboundEmbedField

DEFAULT_DIGEST_WINDOW = timedelta(days=7)
MAX_QUOTES_PER_AXIS = 3

EMPTY_DIGEST_LINE = "Sin feedback voluntario en el período."
_FRAMING_LINE = "Anónimo; no es una evaluación oficial."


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

    async def build(self, *, subject_id: SubjectId) -> DigestPayload:
        now = self._now()
        since = now - self._window
        entries = await self._feedback_store.list_entries(subject_id=subject_id, since=since)
        return _digest_payload(entries=entries, since=since, now=now)


def _digest_payload(
    *,
    entries: tuple[FeedbackEntry, ...],
    since: datetime,
    now: datetime,
) -> DigestPayload:
    visible = [entry for entry in entries if not entry.hostile]
    hostile_count = len(entries) - len(visible)
    period = (
        f"{discord_timestamp(since.date(), style='D')} a {discord_timestamp(now.date(), style='D')}"
    )
    title = f"Resumen de feedback voluntario ({period})"
    description_parts = [_FRAMING_LINE]
    if not visible:
        description_parts.append(EMPTY_DIGEST_LINE)

    fields: list[OutboundEmbedField] = []
    body_lines = [f"{title}. {_FRAMING_LINE}"]
    if not visible:
        body_lines.append(EMPTY_DIGEST_LINE)

    for axis in FEEDBACK_STORAGE_AXES:
        axis_entries = [entry for entry in visible if entry.axis is axis]
        field_name = f"{axis.value} (N={len(axis_entries)})"
        quotes = [f'- "{entry.body}"' for entry in axis_entries[-MAX_QUOTES_PER_AXIS:]]
        field_value = "\n".join(quotes) if quotes else "—"
        fields.append(OutboundEmbedField(name=field_name, value=field_value))
        body_lines.append(f"\n{field_name}")
        body_lines.extend(quotes)

    footer: str | None = None
    if hostile_count:
        plural = "mensajes" if hostile_count > 1 else "mensaje"
        footer = (
            f"Moderación: {hostile_count} {plural} con ataques personales "
            "excluidos del resumen y derivados a la autoridad configurada."
        )
        body_lines.append(f"\n{footer}")

    return DigestPayload(
        body="\n".join(body_lines),
        embed=OutboundEmbed(
            title=title,
            description="\n".join(description_parts),
            fields=tuple(fields),
            footer=footer,
        ),
    )
