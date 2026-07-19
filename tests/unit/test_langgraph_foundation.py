"""Unit tests for the ADR-0004 foundation slice (#123).

Covers the composition-root builders and settings surface: the psycopg DSN
derivation, the fail-closed `ChatOpenAI`→proxy model factory, the async
checkpointer/store builders (construction only — real Postgres round-trip lives
in the integration test), and a disposable one-node graph proving `.compile`
against a real checkpointer/store.
"""

from __future__ import annotations

from typing import TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore

from discord_bot.main import (
    build_chat_model,
    build_checkpointer,
    build_store,
    psycopg_dsn_from_database_url,
)
from discord_bot.settings import AppSettings


def _proxy_settings(**overrides: str) -> AppSettings:
    values: dict[str, str] = {
        "discord_token": "discord-token",
        "database_url": "postgresql+psycopg://user:password@localhost:5432/discord_bot",
        "litellm_model_default": "openai/gpt-5-mini",
        "litellm_model_review": "openai/gpt-5",
        "litellm_base_url": "https://litellm.example/v1",
        "litellm_api_key": "sk-proxy-test",
    }
    values.update(overrides)
    return AppSettings(**values)


# --- psycopg DSN derivation -------------------------------------------------


@pytest.mark.parametrize(
    ("database_url", "expected"),
    [
        (
            "postgresql+psycopg://user:password@localhost:5432/discord_bot",
            "postgresql://user:password@localhost:5432/discord_bot",
        ),
        (
            "postgresql+psycopg2://user:password@localhost:5432/discord_bot",
            "postgresql://user:password@localhost:5432/discord_bot",
        ),
        (
            "postgresql://user:password@localhost:5432/discord_bot",
            "postgresql://user:password@localhost:5432/discord_bot",
        ),
        (
            "postgresql+psycopg://host/db?sslmode=require&connect_timeout=10",
            "postgresql://host/db?sslmode=require&connect_timeout=10",
        ),
    ],
)
def test_psycopg_dsn_strips_dialect_and_preserves_query(
    database_url: str,
    expected: str,
) -> None:
    assert psycopg_dsn_from_database_url(database_url) == expected


# --- model factory ----------------------------------------------------------


def test_build_chat_model_uses_default_alias() -> None:
    model = build_chat_model(settings=_proxy_settings())

    assert model.model_name == "openai/gpt-5-mini"


def test_build_chat_model_uses_review_alias_for_review_role() -> None:
    model = build_chat_model("review", settings=_proxy_settings())

    assert model.model_name == "openai/gpt-5"


def test_build_chat_model_review_falls_back_to_default_when_unset() -> None:
    model = build_chat_model("review", settings=_proxy_settings(litellm_model_review=""))

    assert model.model_name == "openai/gpt-5-mini"


def test_build_chat_model_fails_closed_without_base_url() -> None:
    with pytest.raises(RuntimeError, match="LITELLM_BASE_URL"):
        build_chat_model(settings=_proxy_settings(litellm_base_url=""))


def test_build_chat_model_fails_closed_without_api_key() -> None:
    with pytest.raises(RuntimeError, match="LITELLM_API_KEY"):
        build_chat_model(settings=_proxy_settings(litellm_api_key=""))


# --- async checkpointer / store builders (construction only) ----------------


def test_build_checkpointer_returns_unopened_async_context_manager() -> None:
    cm = build_checkpointer(_proxy_settings())

    assert hasattr(cm, "__aenter__") and hasattr(cm, "__aexit__")


def test_build_store_returns_unopened_async_context_manager() -> None:
    cm = build_store(_proxy_settings())

    assert hasattr(cm, "__aenter__") and hasattr(cm, "__aexit__")


# --- settings surface -------------------------------------------------------


def test_appsettings_defaults_for_new_model_layer_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LITELLM_MODEL_REVIEW", "LITELLM_BASE_URL", "LITELLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    settings = AppSettings(
        discord_token="discord-token",
        database_url="postgresql+psycopg://user:password@localhost:5432/discord_bot",
        litellm_model_default="openai/gpt-5-mini",
        _env_file=None,
    )

    assert settings.litellm_model_review == ""
    assert settings.litellm_base_url == ""
    assert settings.litellm_api_key.get_secret_value() == ""


def test_secret_fields_mask_plaintext_in_repr() -> None:
    settings = AppSettings(
        discord_token="discord-token-secret",
        database_url="postgresql+psycopg://user:password@localhost:5432/discord_bot",
        litellm_model_default="openai/gpt-5-mini",
        litellm_api_key="sk-proxy-secret",
        _env_file=None,
    )

    rendered = repr(settings)

    assert "discord-token-secret" not in rendered
    assert "sk-proxy-secret" not in rendered
    assert "**********" in rendered


# --- disposable smoke graph: compile against a real checkpointer + store -----


class _SmokeState(TypedDict):
    count: int


def _bump(state: _SmokeState) -> _SmokeState:
    return {"count": state["count"] + 1}


def _smoke_graph() -> StateGraph:
    graph = StateGraph(_SmokeState)
    graph.add_node("bump", _bump)
    graph.add_edge(START, "bump")
    graph.add_edge("bump", END)
    return graph


def test_smoke_graph_persists_state_through_checkpointer() -> None:
    compiled = _smoke_graph().compile(checkpointer=InMemorySaver(), store=InMemoryStore())
    config = {"configurable": {"thread_id": "smoke-1"}}

    result = compiled.invoke({"count": 0}, config)
    snapshot = compiled.get_state(config)

    assert result["count"] == 1
    assert snapshot.values["count"] == 1
