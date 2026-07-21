"""Compiled A3 administrative orientation graph and agent facade."""

from __future__ import annotations

from typing import Any, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode

from discord_bot.domain.models import AssistanceMode, SubjectId
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.turn import SpecialistReply, ValidatedCode
from discord_bot.graph.agents.a3_admin.nodes import (
    MAX_CONFIG_FIELD_READS,
    collect_tool_results,
    model_node,
    render_node,
    route_after_model,
    route_after_tools,
)
from discord_bot.graph.agents.a3_admin.prompts import A3_SYSTEM
from discord_bot.graph.agents.a3_admin.state import A3Context, A3State
from discord_bot.graph.agents.a3_admin.tools import A3_TOOLS

A3_RECURSION_LIMIT = MAX_CONFIG_FIELD_READS * 3 + 4


def build_a3_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[A3State, A3Context, A3State, A3State]:
    """Compile the explicit model → ToolNode → collect bounded read loop."""
    graph: StateGraph[A3State, A3Context, A3State, A3State] = StateGraph(
        A3State,
        context_schema=A3Context,
    )
    graph.add_node("a3_model", model_node)
    graph.add_node("a3_tools", ToolNode(A3_TOOLS, handle_tool_errors=False))
    graph.add_node("a3_collect", collect_tool_results)
    graph.add_node("a3_render", render_node)
    graph.add_edge(START, "a3_model")
    graph.add_conditional_edges(
        "a3_model",
        route_after_model,
        {"tools": "a3_tools", "render": "a3_render"},
    )
    graph.add_edge("a3_tools", "a3_collect")
    graph.add_conditional_edges(
        "a3_collect",
        route_after_tools,
        {"model": "a3_model", "render": "a3_render"},
    )
    graph.add_edge("a3_render", END)
    return graph.compile(checkpointer=checkpointer)


class A3AdminAgent:
    """Reactive administrative orientation from Config Store."""

    def __init__(
        self,
        *,
        config_store: ConfigStore,
        chat_model: BaseChatModel,
    ) -> None:
        self._config_store = config_store
        self._chat_model = chat_model
        self._graph = build_a3_graph()

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        del assistance_mode, validated_code
        result = await self._graph.ainvoke(
            {
                "messages": [
                    SystemMessage(content=A3_SYSTEM),
                    HumanMessage(content=message),
                ],
                "model_calls": 0,
                "read_count": 0,
                "lookups": (),
                "defer_reason": None,
            },
            context=A3Context(
                subject_id=subject_id,
                config_store=self._config_store,
                chat_model=self._chat_model,
            ),
            config={"recursion_limit": A3_RECURSION_LIMIT},
        )
        return cast(SpecialistReply, result["reply"])
