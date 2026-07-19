"""Short-lived AsyncSession helpers for persistence adapters."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

AsyncSessionFactory = async_sessionmaker[AsyncSession]


def create_async_session_factory(database_url: str) -> AsyncSessionFactory:
    """Build an ``async_sessionmaker`` for ``database_url`` (psycopg or aiosqlite)."""
    engine = create_async_engine(database_url)
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def session_scope(session_factory: AsyncSessionFactory) -> AsyncIterator[AsyncSession]:
    """Open a short-lived session; commit on success, roll back on error."""
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
