"""Application settings loaded from environment variables."""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Environment-backed configuration for the composition root."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    discord_token: str
    database_url: str
    litellm_model_default: str
    litellm_model_review: str = ""
    litellm_embedding_model: str = ""
    litellm_base_url: str = ""
    litellm_api_key: str = ""
    a3_human_referral: str = "Consultá el canal oficial de la cátedra."
    observability_enabled: bool = False
    observability_recorder: Literal["logging", "jsonl"] = "logging"
    observability_trace_path: str = "agent-traces.jsonl"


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

    Extends :class:`DatabaseSettings` with the embedding model alias; both
    default to empty so the CLI can emit a friendly "not set" message
    instead of a validation traceback.
    """

    litellm_embedding_model: str = ""
