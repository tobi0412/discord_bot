"""SQLAlchemy implementation of ConfigUpdateDraftStore."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.config_store_row_mapping import (
    map_config_store_value_to_row_text,
    map_row_text_to_config_store_value,
)
from discord_bot.adapters.persistence.models import (
    ConfigUpdateDraftFieldRow,
    ConfigUpdateDraftRow,
)
from discord_bot.domain.models import (
    ConfigStoreField,
    ConfigUpdateDraft,
    ConfigUpdateDraftField,
    ConfigUpdateDraftId,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.config_update_draft_store import ConfigUpdateDraftStore


class SqlAlchemyConfigUpdateDraftStore(ConfigUpdateDraftStore):
    """Persist pending config update drafts and their candidate fields."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = asyncio.Lock()

    async def create(self, *, draft: ConfigUpdateDraft) -> None:
        async with self._lock:
            await asyncio.to_thread(self._create_sync, draft)

    def _create_sync(self, draft: ConfigUpdateDraft) -> None:
        self._session.add(
            ConfigUpdateDraftRow(
                draft_id=str(draft.draft_id),
                subject_id=str(draft.subject_id),
                created_by=str(draft.created_by),
                created_at=draft.created_at.isoformat(),
                expires_at=draft.expires_at.isoformat(),
            )
        )
        for field in draft.fields:
            self._session.add(
                ConfigUpdateDraftFieldRow(
                    draft_id=str(draft.draft_id),
                    field_key=field.field.value,
                    proposed_value_text=map_config_store_value_to_row_text(
                        field.field, field.proposed_value
                    ),
                    source_fragment=field.source_fragment,
                    observed_source_version=(
                        str(field.observed_source_version)
                        if field.observed_source_version is not None
                        else None
                    ),
                    confirmed=field.confirmed,
                )
            )
        self._session.commit()

    async def get_active(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
        now: datetime,
    ) -> ConfigUpdateDraft | None:
        async with self._lock:
            return await asyncio.to_thread(
                self._get_active_sync,
                subject_id=subject_id,
                draft_id=draft_id,
                now=now,
            )

    def _get_active_sync(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
        now: datetime,
    ) -> ConfigUpdateDraft | None:
        row = self._session.get(ConfigUpdateDraftRow, str(draft_id))
        if row is None or row.subject_id != str(subject_id):
            return None
        if datetime.fromisoformat(row.expires_at) <= now:
            return None
        field_rows = self._session.scalars(
            select(ConfigUpdateDraftFieldRow)
            .where(ConfigUpdateDraftFieldRow.draft_id == str(draft_id))
            .order_by(ConfigUpdateDraftFieldRow.field_key),
        ).all()
        return _rows_to_draft(row, field_rows)

    async def mark_fields_confirmed(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
        fields: tuple[ConfigStoreField, ...],
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._mark_fields_confirmed_sync,
                subject_id=subject_id,
                draft_id=draft_id,
                fields=fields,
            )

    def _mark_fields_confirmed_sync(
        self,
        *,
        subject_id: SubjectId,
        draft_id: ConfigUpdateDraftId,
        fields: tuple[ConfigStoreField, ...],
    ) -> None:
        draft_row = self._session.get(ConfigUpdateDraftRow, str(draft_id))
        if draft_row is None or draft_row.subject_id != str(subject_id):
            return
        for field in fields:
            row = self._session.get(ConfigUpdateDraftFieldRow, (str(draft_id), field.value))
            if row is not None:
                row.confirmed = True
        self._session.commit()


def _rows_to_draft(
    row: ConfigUpdateDraftRow,
    field_rows: Sequence[ConfigUpdateDraftFieldRow],
) -> ConfigUpdateDraft:
    fields = tuple(
        ConfigUpdateDraftField(
            field=ConfigStoreField(field_row.field_key),
            proposed_value=map_row_text_to_config_store_value(
                ConfigStoreField(field_row.field_key), field_row.proposed_value_text
            ),
            source_fragment=field_row.source_fragment,
            observed_source_version=(
                SourceVersion(field_row.observed_source_version)
                if field_row.observed_source_version is not None
                else None
            ),
            confirmed=field_row.confirmed,
        )
        for field_row in field_rows
    )
    return ConfigUpdateDraft(
        draft_id=ConfigUpdateDraftId(row.draft_id),
        subject_id=SubjectId(row.subject_id),
        created_by=UserId(row.created_by),
        created_at=datetime.fromisoformat(row.created_at),
        expires_at=datetime.fromisoformat(row.expires_at),
        fields=fields,
    )
