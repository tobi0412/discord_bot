"""Config Update Draft Store port — pending /actualizar-catedra proposals."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from discord_bot.domain.models import (
    ConfigStoreField,
    ConfigUpdateDraft,
    ConfigUpdateDraftId,
    SubjectId,
)


class ConfigUpdateDraftStore(Protocol):
    """Persist drafts awaiting confirmation; never administrative truth."""

    async def create(self, *, draft: ConfigUpdateDraft) -> None:
        """Persist a new pending draft with its candidate fields."""

    async def get_active(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
        now: datetime,
    ) -> ConfigUpdateDraft | None:
        """Return the draft when it exists for the subject and has not expired."""

    async def mark_fields_confirmed(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
        fields: tuple[ConfigStoreField, ...],
    ) -> None:
        """Record that the given draft fields were published and cannot re-confirm."""
