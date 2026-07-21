"""Compiled A5 feedback graph and specialist facade."""

from __future__ import annotations

from typing import Any, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from discord_bot.domain.models import AssistanceMode, SubjectId
from discord_bot.domain.ports.feedback_store import FeedbackStore
from discord_bot.domain.ports.hostile_feedback_escalation import HostileFeedbackEscalation
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.turn import SpecialistReply, ValidatedCode
from discord_bot.graph.agents.a5_feedback.nodes import (
    classify_node,
    normalize_node,
    store_or_reject_node,
)
from discord_bot.graph.agents.a5_feedback.state import A5Context, A5State


def build_a5_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[A5State, A5Context, A5State, A5State]:
    """Compile the visible ``normalize -> classify -> store_or_reject`` flow."""
    graph: StateGraph[A5State, A5Context, A5State, A5State] = StateGraph(
        A5State,
        context_schema=A5Context,
    )
    graph.add_node("a5_normalize", normalize_node)
    graph.add_node("a5_classify", classify_node)
    graph.add_node("a5_store_or_reject", store_or_reject_node)
    graph.add_edge(START, "a5_normalize")
    graph.add_edge("a5_normalize", "a5_classify")
    graph.add_edge("a5_classify", "a5_store_or_reject")
    graph.add_edge("a5_store_or_reject", END)
    return graph.compile(checkpointer=checkpointer)


class A5FeedbackAgent:
    """Voluntary feedback intake through A5's compiled StateGraph."""

    def __init__(
        self,
        *,
        feedback_store: FeedbackStore,
        chat_model: BaseChatModel,
        safety_classifier: SafetyClassifier,
        hostile_escalation: HostileFeedbackEscalation | None = None,
    ) -> None:
        self._feedback_store = feedback_store
        self._chat_model = chat_model
        self._safety_classifier = safety_classifier
        self._hostile_escalation = hostile_escalation
        self._graph = build_a5_graph()

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        del assistance_mode, validated_code
        final = cast(
            A5State,
            await self._graph.ainvoke(
                {"message": message},
                context=A5Context(
                    subject_id=subject_id,
                    feedback_store=self._feedback_store,
                    chat_model=self._chat_model,
                    safety_classifier=self._safety_classifier,
                    hostile_escalation=self._hostile_escalation,
                ),
            ),
        )
        return cast(SpecialistReply, final["reply"])
