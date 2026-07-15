"""Integration tests for the async Postgres checkpointer/store builders (#123).

These require a real PostgreSQL instance via ``DATABASE_URL`` and are excluded
from the unit ship gate. They own the ``async with … : await .setup()``
lifecycle and prove a real checkpoint/store round-trip — the concern #123 defers
from the unit smoke (which uses the in-memory savers).
"""

from __future__ import annotations

import os
from typing import TypedDict

import pytest
from langgraph.graph import END, START, StateGraph

from discord_bot.main import build_checkpointer, build_store
from discord_bot.settings import AppSettings

pytestmark = pytest.mark.integration


def _postgres_settings() -> AppSettings:
    database_url = os.environ.get("DATABASE_URL", "")
    if "postgresql" not in database_url:
        pytest.skip("DATABASE_URL is not set to a PostgreSQL instance")
    return AppSettings(
        discord_token="integration-token",
        database_url=database_url,
        litellm_model_default="openai/gpt-5-mini",
    )


class _State(TypedDict):
    count: int


def _bump(state: _State) -> _State:
    return {"count": state["count"] + 1}


async def test_async_postgres_checkpointer_round_trip() -> None:
    settings = _postgres_settings()
    async with build_checkpointer(settings) as saver:
        await saver.setup()
        graph = StateGraph(_State)
        graph.add_node("bump", _bump)
        graph.add_edge(START, "bump")
        graph.add_edge("bump", END)
        compiled = graph.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": "it-123-checkpointer"}}

        result = await compiled.ainvoke({"count": 0}, config)
        snapshot = await compiled.aget_state(config)

    assert result["count"] == 1
    assert snapshot.values["count"] == 1


async def test_async_postgres_store_round_trip() -> None:
    settings = _postgres_settings()
    async with build_store(settings) as store:
        await store.setup()
        await store.aput(("it-123-ns",), "k", {"v": 1})
        item = await store.aget(("it-123-ns",), "k")

    assert item is not None
    assert item.value == {"v": 1}
