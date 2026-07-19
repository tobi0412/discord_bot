"""Compiled A2 graph and specialist-compatible agent facade."""

from __future__ import annotations

from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from discord_bot.domain.models import AssistanceMode, SubjectId
from discord_bot.domain.ports.embedding_client import TextEmbeddingClient
from discord_bot.domain.ports.kb_store import KbStore
from discord_bot.domain.ports.vector_store import VectorStore
from discord_bot.domain.turn import SpecialistReply, ValidatedCode
from discord_bot.graph.agents.a2_tutor.nodes import search_kb_node, tutor_answer_node
from discord_bot.graph.agents.a2_tutor.state import (
    DEFAULT_MAX_CHARS_PER_MATERIAL,
    A2Context,
    A2State,
)


def build_a2_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[A2State, A2Context, A2State, A2State]:
    """Compile the explicit single-shot ``search_kb -> tutor_answer`` subgraph."""
    graph: StateGraph[A2State, A2Context, A2State, A2State] = StateGraph(
        A2State,
        context_schema=A2Context,
    )
    graph.add_node("search_kb", search_kb_node)
    graph.add_node("tutor_answer", tutor_answer_node)
    graph.add_edge(START, "search_kb")
    graph.add_edge("search_kb", "tutor_answer")
    graph.add_edge("tutor_answer", END)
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
                {"message": message, "assistance_mode": assistance_mode},
                context=context,
            ),
        )
        return final["reply"]
