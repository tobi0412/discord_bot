"""Shared async SQLite session factory for persistence adapter unit tests."""

from __future__ import annotations

from pathlib import Path

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.session_scope import (
    AsyncSessionFactory,
    create_async_session_factory,
)


def async_sqlite_session_factory(db_path: Path) -> AsyncSessionFactory:
    """Migrate ``db_path`` with sync Alembic, then return an async session factory."""
    sync_url = f"sqlite:///{db_path}"
    upgrade_to_head(sync_url)
    return create_async_session_factory(f"sqlite+aiosqlite:///{db_path}")
