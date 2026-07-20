"""LangSmith privacy is configured globally without an application trace stack."""

from __future__ import annotations

import os
from pathlib import Path

from discord_bot.settings import AppSettings


def test_env_example_enforces_metadata_only_langsmith_and_disables_local_egress() -> None:
    env_example = Path(".env.example").read_text(encoding="utf-8")

    assert "LANGSMITH_TRACING=false" in env_example
    assert "LANGSMITH_API_KEY=" in env_example
    assert "LANGSMITH_PROJECT=" in env_example
    assert "LANGSMITH_HIDE_INPUTS=true" in env_example
    assert "LANGSMITH_HIDE_OUTPUTS=true" in env_example
    assert os.environ["LANGSMITH_TRACING"] == "false"
    assert os.environ["LANGSMITH_HIDE_INPUTS"] == "true"
    assert os.environ["LANGSMITH_HIDE_OUTPUTS"] == "true"


def test_legacy_observability_settings_and_env_are_absent() -> None:
    env_example = Path(".env.example").read_text(encoding="utf-8")

    assert not {
        "observability_enabled",
        "observability_recorder",
        "observability_trace_path",
    } & set(AppSettings.model_fields)
    assert "OBSERVABILITY_ENABLED" not in env_example
    assert "OBSERVABILITY_RECORDER" not in env_example
    assert "OBSERVABILITY_TRACE_PATH" not in env_example
