"""Alembic migration runner for persistence adapters."""

from __future__ import annotations

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

from discord_bot.settings import DatabaseSettings

_PERSISTENCE_DIR = Path(__file__).resolve().parent
ALEMBIC_INI = _PERSISTENCE_DIR / "alembic.ini"


def database_url_from_env() -> str:
    """Return ``DATABASE_URL`` loaded from the environment or ``.env``."""
    url = DatabaseSettings().database_url
    if url.strip() == "":
        msg = "DATABASE_URL is not set (see .env.example)"
        raise RuntimeError(msg)
    return url


def upgrade_to_head(database_url: str) -> None:
    """Apply all persistence Alembic revisions to ``database_url``."""
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")


def main() -> None:
    """Upgrade the persistence schema to the latest Alembic revision."""
    try:
        upgrade_to_head(database_url_from_env())
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc


def run() -> int:
    """Run migrations and return a process exit code."""
    try:
        main()
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 1
    return 0


if __name__ == "__main__":
    sys.exit(run())
