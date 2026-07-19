"""Shared helpers for graph/memory unit tests."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.turn import StmSnapshot
from discord_bot.graph.memory.session_memory import session_thread_id


class _StmState(TypedDict, total=False):
    stm: StmSnapshot | None


async def write_stm_checkpoint(
    saver: BaseCheckpointSaver[Any],
    *,
    user_id: UserId,
    subject_id: SubjectId,
    session_token: str,
    snapshot: StmSnapshot,
) -> None:
    """Populate a real checkpoint carrying an ``stm`` channel on the session thread."""

    async def _node(state: _StmState) -> dict[str, Any]:
        return {"stm": snapshot}

    graph = StateGraph(_StmState)
    graph.add_node("n", _node)
    graph.add_edge(START, "n")
    graph.add_edge("n", END)
    compiled = graph.compile(checkpointer=saver)
    await compiled.ainvoke(
        {},
        config={
            "configurable": {"thread_id": session_thread_id(user_id, subject_id, session_token)}
        },
    )
