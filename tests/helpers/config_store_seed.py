"""Test helpers for persistence-backed Config Store."""

from __future__ import annotations

from discord_bot.adapters.persistence.config_store_row_mapping import (
    map_config_store_value_to_row_text,
)
from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.models import ConfigStoreFieldRow
from discord_bot.adapters.persistence.session_scope import AsyncSessionFactory, session_scope
from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigStoreFieldValue,
)
from discord_bot.domain.models import (
    SourceVersion,
    SubjectId,
)


def upgrade_config_store_to_head(database_url: str) -> None:
    """Apply all Config Store Alembic migrations to the database at database_url."""
    upgrade_to_head(database_url)


async def seed_config_store_field(
    session_factory: AsyncSessionFactory,
    *,
    subject_id: SubjectId,
    field: ConfigStoreField,
    value: ConfigStoreFieldValue,
    source_version: SourceVersion,
) -> None:
    """Insert or replace a Config Store field row for integration tests."""
    async with session_scope(session_factory) as session:
        await session.merge(
            ConfigStoreFieldRow(
                subject_id=str(subject_id),
                field_key=field.value,
                value_text=map_config_store_value_to_row_text(field, value),
                source_version=str(source_version),
            )
        )
