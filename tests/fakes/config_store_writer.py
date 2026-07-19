"""In-memory ConfigStoreWriter fake for tests."""

from __future__ import annotations

from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigStoreFieldValue,
)
from discord_bot.domain.models import (
    SourceVersion,
    SubjectId,
)
from discord_bot.domain.ports.config_store_writer import (
    ConfigStoreFieldPublished,
    ConfigStoreWriteResult,
    ConfigStoreWriteUnavailable,
)
from tests.fakes.config_store import FakeConfigStore


class FakeConfigStoreWriter:
    """Records publishes with generated versions; optionally propagates to a read fake."""

    def __init__(
        self,
        *,
        config_store: FakeConfigStore | None = None,
        unavailable: bool = False,
    ) -> None:
        self._config_store = config_store
        self._unavailable = unavailable
        self._counter = 0
        self.published: list[tuple[SubjectId, ConfigStoreField, ConfigStoreFieldValue]] = []

    async def publish_field(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
        value: ConfigStoreFieldValue,
    ) -> ConfigStoreWriteResult:
        if self._unavailable:
            return ConfigStoreWriteUnavailable()
        self._counter += 1
        source_version = SourceVersion(f"v{self._counter}")
        self.published.append((subject_id, field, value))
        if self._config_store is not None:
            self._config_store.seed_field(
                subject_id=subject_id,
                field=field,
                value=value,
                source_version=source_version,
            )
        return ConfigStoreFieldPublished(source_version=source_version)

    def set_unavailable(self, unavailable: bool) -> None:
        """Control the external-write boundary between confirmation attempts."""
        self._unavailable = unavailable
