"""Compiled A6 human-in-the-loop confirmation graph."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from discord_bot.graph.agents.a6_curator.nodes import (
    extract_config_update,
    guard_resume,
    pause_for_confirmation,
    publish_confirmed_fields,
)
from discord_bot.graph.agents.a6_curator.state import (
    A6ConfirmationContext,
    A6ConfirmationState,
)

type CompiledA6Graph = CompiledStateGraph[
    A6ConfirmationState,
    A6ConfirmationContext,
    A6ConfirmationState,
    A6ConfirmationState,
]


def build_a6_graph(checkpointer: BaseCheckpointSaver[Any]) -> CompiledA6Graph:
    """Compile A6's durable extract-confirm-publish graph."""
    graph: StateGraph[
        A6ConfirmationState,
        A6ConfirmationContext,
        A6ConfirmationState,
        A6ConfirmationState,
    ] = StateGraph(A6ConfirmationState, context_schema=A6ConfirmationContext)
    graph.add_node("extract", extract_config_update)
    graph.add_node("pause", pause_for_confirmation)
    graph.add_node("resume_guard", guard_resume)
    graph.add_node("publish", publish_confirmed_fields)
    graph.add_edge(START, "extract")
    graph.add_conditional_edges("extract", _after_extraction, ["pause", END])
    graph.add_edge("pause", "resume_guard")
    graph.add_conditional_edges("resume_guard", _after_resume_guard, ["pause", "publish", END])
    graph.add_conditional_edges("publish", _after_publish, ["pause", END])
    return graph.compile(checkpointer=checkpointer)


def build_a6_confirmation_graph(checkpointer: BaseCheckpointSaver[Any]) -> CompiledA6Graph:
    """Compatibility alias for callers using the former graph-builder name."""
    return build_a6_graph(checkpointer)


def _after_extraction(state: A6ConfirmationState) -> str:
    return "pause" if state.get("draft") is not None else END


def _after_resume_guard(state: A6ConfirmationState) -> str:
    if state.get("terminal_reason") == "expired":
        return END
    if state.get("outcome") is not None:
        return "pause"
    return "publish"


def _after_publish(state: A6ConfirmationState) -> str:
    return END if state.get("terminal_reason") == "completed" else "pause"
