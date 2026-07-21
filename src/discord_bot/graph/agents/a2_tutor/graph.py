"""Compiled A2 graph and specialist-compatible agent facade."""

from __future__ import annotations

from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode

from discord_bot.domain.config_update import ConfigStoreField
from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.kb_label_match import (
    AmbiguousEvaluables,
    SkipAnchoredRetrieval,
    ambiguous_evaluables_body,
    match_kb_materials_by_label,
    missing_consigna_body,
    resolve_anchored_label,
)
from discord_bot.domain.models import AssistanceMode, SubjectId
from discord_bot.domain.ports.config_store import ConfigStore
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
    graph.add_node("a2_model", model_node)
    graph.add_node("a2_tools", ToolNode([search_kb], handle_tool_errors=False))
    graph.add_node("a2_collect", collect_tool_results)
    graph.add_node("a2_answer", answer_node)
    graph.add_node("a2_critique", critique_node)
    graph.add_node("a2_revise", revise_node)
    graph.add_node("a2_finalize", finalize_node)
    graph.add_edge(START, "a2_model")
    graph.add_conditional_edges(
        "a2_model",
        route_after_model,
        {
            "tools": "a2_tools",
            "critique": "a2_critique",
            "answer": "a2_answer",
            "finalize": "a2_finalize",
        },
    )
    graph.add_edge("a2_tools", "a2_collect")
    graph.add_conditional_edges(
        "a2_collect",
        route_after_collect,
        {
            "model": "a2_model",
            "answer": "a2_answer",
            "finalize": "a2_finalize",
        },
    )
    graph.add_edge("a2_answer", "a2_critique")
    graph.add_conditional_edges(
        "a2_critique",
        route_after_critique,
        {
            "revise": "a2_revise",
            "finalize": "a2_finalize",
        },
    )
    graph.add_edge("a2_revise", "a2_finalize")
    graph.add_edge("a2_finalize", END)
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
        config_store: ConfigStore | None = None,
        max_chars_per_material: int = DEFAULT_MAX_CHARS_PER_MATERIAL,
    ) -> None:
        self._chat_model = chat_model
        self._kb_store = kb_store
        self._vector_store = vector_store
        self._embedding_client = embedding_client
        self._config_store = config_store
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
        preloaded, early = await self._anchored_consigna_preload(
            subject_id=subject_id,
            message=message,
            assistance_mode=assistance_mode,
        )
        if early is not None:
            return early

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
                    "materials": preloaded,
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

    async def _anchored_consigna_preload(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode,
    ) -> tuple[tuple[KbMaterial, ...], SpecialistReply | None]:
        if self._config_store is None:
            return (), None
        field = await self._config_store.get_field(
            subject_id=subject_id,
            field=ConfigStoreField.ACTIVE_EVALUABLES,
        )
        published = field.published()
        if published is None:
            return (), None
        value, _version = published
        if not isinstance(value, tuple):
            return (), None
        evaluables = value
        label_decision = resolve_anchored_label(
            message=message,
            assistance_mode=assistance_mode,
            active_evaluables=evaluables,
        )
        match label_decision:
            case SkipAnchoredRetrieval():
                return (), None
            case AmbiguousEvaluables(labels=labels):
                return (), SpecialistReply(
                    body=ambiguous_evaluables_body(labels),
                    handoff_required=False,
                )
            case str() as label:
                materials = await self._kb_store.list_materials(subject_id=subject_id)
                matched = match_kb_materials_by_label(materials=materials, label=label)
                if not matched:
                    return (), SpecialistReply(
                        body=missing_consigna_body(label),
                        handoff_required=False,
                    )
                return matched, None
            case _:
                return (), None
