"""SQLAlchemy implementation of ConfigStoreWriter."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.config_store_row_mapping import (
    map_config_store_value_to_row_text,
)
from discord_bot.adapters.persistence.models import (
    ConfigStoreFieldHistoryRow,
    ConfigStoreFieldRow,
)
from discord_bot.adapters.persistence.session_locks import session_lock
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
        session: Session,
        *,
        now: Callable[[], datetime] | None = None,
        source_version_factory: Callable[[], SourceVersion] | None = None,
    ) -> None:
        self._session = session
        self._now = now or (lambda: datetime.now(UTC))
        self._source_version_factory = source_version_factory or _default_source_version
        self._lock = session_lock(session)

    async def publish_field(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
        value: ConfigStoreFieldValue,
    ) -> ConfigStoreWriteResult:
        async with self._lock:
            return await asyncio.to_thread(
                self._publish_field_sync,
                subject_id=subject_id,
                field=field,
                value=value,
            )

    def _publish_field_sync(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
        value: ConfigStoreFieldValue,
    ) -> ConfigStoreWriteResult:
        try:
            value_text = map_config_store_value_to_row_text(field, value)
            source_version = self._source_version_factory()
            self._session.merge(
                ConfigStoreFieldRow(
                    subject_id=str(subject_id),
                    field_key=field.value,
                    value_text=value_text,
                    source_version=str(source_version),
                )
            )
            self._session.add(
                ConfigStoreFieldHistoryRow(
                    subject_id=str(subject_id),
                    field_key=field.value,
                    source_version=str(source_version),
                    value_text=value_text,
                    published_at=self._now().isoformat(),
                )
            )
            self._session.commit()
        except (SQLAlchemyError, TypeError):
            logger.exception("config store publish failed")
            self._session.rollback()
            return ConfigStoreWriteUnavailable()
        return ConfigStoreFieldPublished(source_version=source_version)
