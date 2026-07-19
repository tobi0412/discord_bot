"""Outbound persistence adapter: SQLAlchemy models, Alembic migrations, stores."""

from discord_bot.adapters.persistence.sqlalchemy_config_store import SqlAlchemyConfigStore

__all__ = ["SqlAlchemyConfigStore"]
