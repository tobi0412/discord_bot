"""SQLAlchemy implementation of ConfigStore."""

from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.config_store_row_mapping import (
    map_row_text_to_config_store_value,
)
from discord_bot.adapters.persistence.models import ConfigStoreFieldRow
from discord_bot.domain.models import (
    ConfigStoreField,
    ConfigStoreFieldAvailable,
    ConfigStoreFieldResult,
    ConfigStoreFieldUnavailable,
    SourceVersion,
    SubjectId,
)
from discord_bot.domain.ports.config_store import ConfigStore


class SqlAlchemyConfigStore(ConfigStore):
    """Read published Config Store fields from the config_store_fields table."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = asyncio.Lock()

    async def get_field(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
    ) -> ConfigStoreFieldResult:
        async with self._lock:
            return await asyncio.to_thread(
                self._get_field_sync,
                subject_id=subject_id,
                field=field,
            )

    def _get_field_sync(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
    ) -> ConfigStoreFieldResult:
        row = self._session.scalar(
            select(ConfigStoreFieldRow).where(
                ConfigStoreFieldRow.subject_id == str(subject_id),
                ConfigStoreFieldRow.field_key == field.value,
            ),
        )
        if row is None:
            return ConfigStoreFieldUnavailable()
        value = map_row_text_to_config_store_value(field, row.value_text)
        return ConfigStoreFieldAvailable(
            value=value,
            source_version=SourceVersion(row.source_version),
        )


def config_store_from_session(session: Session) -> ConfigStore:
    """Return a ConfigStore backed by the given SQLAlchemy session."""
    return SqlAlchemyConfigStore(session)
