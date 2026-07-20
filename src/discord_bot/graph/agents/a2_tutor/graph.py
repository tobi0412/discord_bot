"""Compiled A2 graph and specialist-compatible agent facade."""

from __future__ import annotations

from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode

from discord_bot.domain.models import AssistanceMode, SubjectId
from discord_bot.domain.ports.embedding_client import TextEmbeddingClient
from discord_bot.domain.ports.kb_store import KbStore
from discord_bot.domain.ports.vector_store import VectorStore
from discord_bot.domain.turn import SpecialistReply, ValidatedCode
from discord_bot.graph.agents.a2_tutor.nodes import (
    answer_node,
    collect_tool_results,
    critique_node,
    finalize_node,
    model_node,
    revise_node,
    route_after_collect,
    route_after_critique,
    route_after_model,
)
from discord_bot.graph.agents.a2_tutor.state import (
    DEFAULT_MAX_CHARS_PER_MATERIAL,
    MAX_SEARCH_ROUNDS,
    A2Context,
    A2State,
)
from discord_bot.graph.agents.a2_tutor.tools import search_kb

# model→tools→collect per search hop, plus answer/critique/revise/finalize slack.
A2_RECURSION_LIMIT = MAX_SEARCH_ROUNDS * 3 + 8


def build_a2_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[A2State, A2Context, A2State, A2State]:
    """Compile bounded ReAct retrieval + one-shot reflection for A2."""
    graph: StateGraph[A2State, A2Context, A2State, A2State] = StateGraph(
        A2State,
        context_schema=A2Context,
    )
    graph.add_node("model", model_node)
    graph.add_node("tools", ToolNode([search_kb], handle_tool_errors=False))
    graph.add_node("collect", collect_tool_results)
    graph.add_node("answer", answer_node)
    graph.add_node("critique", critique_node)
    graph.add_node("revise", revise_node)
    graph.add_node("finalize", finalize_node)
    graph.add_edge(START, "model")
    graph.add_conditional_edges(
        "model",
        route_after_model,
        ["tools", "critique", "answer", "finalize"],
    )
    graph.add_edge("tools", "collect")
    graph.add_conditional_edges(
        "collect",
        route_after_collect,
        ["model", "answer", "finalize"],
    )
    graph.add_edge("answer", "critique")
    graph.add_conditional_edges(
        "critique",
        route_after_critique,
        ["revise", "finalize"],
    )
    graph.add_edge("revise", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)


class A2TutorAgent:
    """Specialist-compatible wrapper around A2's native tool subgraph."""

    def __init__(
        self,
        *,
        chat_model: BaseChatModel,
        kb_store: KbStore,
        vector_store: VectorStore | None = None,
        embedding_client: TextEmbeddingClient | None = None,
        max_chars_per_material: int = DEFAULT_MAX_CHARS_PER_MATERIAL,
    ) -> None:
        self._chat_model = chat_model
        self._kb_store = kb_store
        self._vector_store = vector_store
        self._embedding_client = embedding_client
        self._max_chars_per_material = max_chars_per_material
        self._graph = build_a2_graph()

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        context = A2Context(
            subject_id=subject_id,
            chat_model=self._chat_model,
            kb_store=self._kb_store,
            vector_store=self._vector_store,
            embedding_client=self._embedding_client,
            validated_code=validated_code,
            max_chars_per_material=self._max_chars_per_material,
        )
        final = cast(
            A2State,
            await self._graph.ainvoke(
                {
                    "message": message,
                    "assistance_mode": assistance_mode,
                    "search_count": 0,
                    "materials": (),
                    "retrieval_unavailable": False,
                    "draft": None,
                    "critique": None,
                    "revise_used": False,
                },
                context=context,
                config={"recursion_limit": A2_RECURSION_LIMIT},
            ),
        )
        return final["reply"]
