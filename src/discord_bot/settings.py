"""Application settings loaded from environment variables."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Environment-backed configuration for the composition root."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    discord_token: SecretStr
    database_url: str
    litellm_model_default: str
    litellm_model_review: str = ""
    litellm_embedding_model: str = ""
    litellm_embedding_timeout_seconds: float = 120.0
    litellm_base_url: str = ""
    litellm_api_key: SecretStr = SecretStr("")


class DatabaseSettings(BaseSettings):
    """Database configuration for migration and seed CLIs.

    Loads ``DATABASE_URL`` from the process environment or ``.env`` so the
    persistence tools behave like the bot, which reads ``.env`` via
    :class:`AppSettings`. ``database_url`` defaults to empty so callers can
    emit a friendly "not set" message instead of a validation traceback.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = ""


class KbIndexRebuildSettings(DatabaseSettings):
    """Configuration for the KB vector index rebuild CLI.

    Extends :class:`DatabaseSettings` with the embedding model alias and the
    LiteLLM proxy credentials; defaults stay empty so the CLI can emit a
    friendly "not set" message instead of a validation traceback.
    """

    litellm_embedding_model: str = ""
    litellm_embedding_timeout_seconds: float = 120.0
    litellm_base_url: str = ""
    litellm_api_key: SecretStr = SecretStr("")
