"""SQLAlchemy implementation of ConfigStoreWriter."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.exc import SQLAlchemyError

from discord_bot.adapters.persistence.config_store_row_mapping import (
    map_config_store_value_to_row_text,
)
from discord_bot.adapters.persistence.models import (
    ConfigStoreFieldHistoryRow,
    ConfigStoreFieldRow,
)
from discord_bot.adapters.persistence.session_scope import AsyncSessionFactory, session_scope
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
    ConfigStoreWriter,
    ConfigStoreWriteResult,
    ConfigStoreWriteUnavailable,
)

logger = logging.getLogger(__name__)


def _default_source_version() -> SourceVersion:
    return SourceVersion(uuid.uuid4().hex[:12])


class SqlAlchemyConfigStoreWriter(ConfigStoreWriter):
    """Publish confirmed fields into config_store_fields with version history."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        *,
        now: Callable[[], datetime] | None = None,
        source_version_factory: Callable[[], SourceVersion] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._now = now or (lambda: datetime.now(UTC))
        self._source_version_factory = source_version_factory or _default_source_version

    async def publish_field(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
        value: ConfigStoreFieldValue,
    ) -> ConfigStoreWriteResult:
        try:
            async with session_scope(self._session_factory) as session:
                value_text = map_config_store_value_to_row_text(field, value)
                source_version = self._source_version_factory()
                await session.merge(
                    ConfigStoreFieldRow(
                        subject_id=str(subject_id),
                        field_key=field.value,
                        value_text=value_text,
                        source_version=str(source_version),
                    )
                )
                session.add(
                    ConfigStoreFieldHistoryRow(
                        subject_id=str(subject_id),
                        field_key=field.value,
                        source_version=str(source_version),
                        value_text=value_text,
                        published_at=self._now(),
                    )
                )
                return ConfigStoreFieldPublished(source_version=source_version)
        except (SQLAlchemyError, TypeError):
            logger.exception("config store publish failed")
            return ConfigStoreWriteUnavailable()
