"""In-memory ConfigStore fake for tests."""

from __future__ import annotations

from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigStoreFieldAvailable,
    ConfigStoreFieldResult,
    ConfigStoreFieldUnavailable,
    ConfigStoreFieldValue,
)
from discord_bot.domain.models import (
    SourceVersion,
    SubjectId,
)


class FakeConfigStore:
    """Partitioned Config Store storage keyed by (subject_id, config_store_field)."""

    def __init__(self) -> None:
        self._fields: dict[
            tuple[SubjectId, ConfigStoreField],
            tuple[ConfigStoreFieldValue, SourceVersion],
        ] = {}
        self.requests: list[tuple[SubjectId, ConfigStoreField]] = []

    def seed_field(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
        value: ConfigStoreFieldValue,
        source_version: SourceVersion,
    ) -> None:
        """Insert or replace a published Config Store field value for tests."""
        self._fields[(subject_id, field)] = (value, source_version)

    async def get_field(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
    ) -> ConfigStoreFieldResult:
        self.requests.append((subject_id, field))
        key = (subject_id, field)
        if key not in self._fields:
            return ConfigStoreFieldUnavailable()
        value, source_version = self._fields[key]
        return ConfigStoreFieldAvailable(value=value, source_version=source_version)
