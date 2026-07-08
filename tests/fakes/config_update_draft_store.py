"""In-memory ConfigUpdateDraftStore fake for tests."""

from __future__ import annotations

from datetime import datetime

from discord_bot.domain.models import (
    ConfigStoreField,
    ConfigUpdateDraft,
    ConfigUpdateDraftField,
    ConfigUpdateDraftId,
    SubjectId,
)


class FakeConfigUpdateDraftStore:
    """Draft storage keyed by (subject_id, draft_id) with expiry filtering."""

    def __init__(self) -> None:
        self._drafts: dict[tuple[SubjectId, ConfigUpdateDraftId], ConfigUpdateDraft] = {}

    async def create(self, *, draft: ConfigUpdateDraft) -> None:
        self._drafts[(draft.subject_id, draft.draft_id)] = draft

    async def get_active(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
        now: datetime,
    ) -> ConfigUpdateDraft | None:
        draft = self._drafts.get((subject_id, draft_id))
        if draft is None or draft.expires_at <= now:
            return None
        return draft

    async def mark_fields_confirmed(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
        fields: tuple[ConfigStoreField, ...],
    ) -> None:
        draft = self._drafts[(subject_id, draft_id)]
        updated_fields = tuple(
            ConfigUpdateDraftField(
                field=item.field,
                proposed_value=item.proposed_value,
                source_fragment=item.source_fragment,
                observed_source_version=item.observed_source_version,
                confirmed=item.confirmed or item.field in fields,
            )
            for item in draft.fields
        )
        self._drafts[(subject_id, draft_id)] = ConfigUpdateDraft(
            draft_id=draft.draft_id,
            subject_id=draft.subject_id,
            created_by=draft.created_by,
            created_at=draft.created_at,
            expires_at=draft.expires_at,
            fields=updated_fields,
        )

    def stored_draft(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
    ) -> ConfigUpdateDraft | None:
        """Return the stored draft without expiry filtering, for assertions."""
        return self._drafts.get((subject_id, draft_id))

    def draft_count(self) -> int:
        """Return how many drafts were persisted, for no-write assertions."""
        return len(self._drafts)
