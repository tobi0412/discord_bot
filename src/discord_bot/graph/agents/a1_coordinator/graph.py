"""Compiled A1 routing graph and coordinator facade."""

from __future__ import annotations

from typing import Any, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from discord_bot.domain.models import SubjectId
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.domain.turn import ActiveSpecialist
from discord_bot.graph.agents.a1_coordinator.nodes import (
    boundary_or_route,
    classify_or_decompose,
    detect_targets,
    deterministic_subject_choice,
    heuristic_hints,
    llm_subject_choice,
)
from discord_bot.graph.agents.a1_coordinator.state import (
    A1Context,
    A1Input,
    A1Output,
    A1Result,
    A1State,
)


def build_a1_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[A1State, A1Context, A1Input, A1Output]:
    """Compile A1's visible, linear router/classifier graph."""
    graph: StateGraph[A1State, A1Context, A1Input, A1Output] = StateGraph(
        A1State,
        context_schema=A1Context,
        input_schema=A1Input,
        output_schema=A1Output,
    )
    graph.add_node("a1_heuristic_hints", heuristic_hints)
    graph.add_node("a1_classify_or_decompose", classify_or_decompose)
    graph.add_node("a1_boundary_or_route", boundary_or_route)
    graph.add_edge(START, "a1_heuristic_hints")
    graph.add_edge("a1_heuristic_hints", "a1_classify_or_decompose")
    graph.add_edge("a1_classify_or_decompose", "a1_boundary_or_route")
    graph.add_edge("a1_boundary_or_route", END)
    return graph.compile(checkpointer=checkpointer)


class A1Coordinator:
    """Classify intent and decompose mixed messages into specialist sub-tasks."""

    def __init__(self, chat_model: BaseChatModel) -> None:
        self._chat_model = chat_model
        self._graph = build_a1_graph()

    async def route(self, *, message: str) -> A1Result:
        """Return sub-task descriptors or a boundary reply."""
        output = cast(
            A1Output,
            await self._graph.ainvoke(
                {"message": message},
                context=A1Context(chat_model=self._chat_model),
            ),
        )
        return output["result"]

    def requires_handoff(self, *, active: ActiveSpecialist, message: str) -> bool:
        """True when the active specialist should defer to A1 for re-routing."""
        targets = detect_targets(message)
        if not targets:
            return False
        if len(targets) > 1:
            return True
        return active not in targets

    async def interpret_subject_choice(
        self,
        *,
        message: str,
        candidates: tuple[SubjectRegistration, ...],
    ) -> SubjectId | None:
        """Interpret a DM subject choice against a closed candidate list."""
        deterministic = deterministic_subject_choice(message=message, candidates=candidates)
        if deterministic is not None:
            return deterministic
        return await llm_subject_choice(
            chat_model=self._chat_model,
            message=message,
            candidates=candidates,
        )
