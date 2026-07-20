"""student_turn — gateway-facing entry for the inbound student pipeline (ADR-0004).

Owns compilation of ``turn_graph`` and session-wrapper assembly. Gateways and
``main`` depend on ``build_student_turn`` / ``StudentTurn``; ``SessionTurnRunner``
and ``turn_graph`` remain internal seams.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from discord_bot.domain.models import OriginVisibility
from discord_bot.domain.ports.assistance_mode_resolver import AssistanceModeResolver
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher, PublishTarget
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.turn import TurnContext
from discord_bot.graph.agents.a1_coordinator import A1Coordinator
from discord_bot.graph.agents.specialist import SpecialistRegistry
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
from discord_bot.graph.memory.session_memory import SessionMemory
from discord_bot.graph.memory.session_turn import (
    SessionTurnRunner,
    StudentTurnCompleted,
    StudentTurnFailClosed,
    StudentTurnResult,
    StudentTurnSafetyUnavailable,
    StudentTurnSubjectUnresolved,
)
from discord_bot.graph.pipeline.turn_graph import build_turn_graph

__all__ = [
    "StudentTurn",
    "StudentTurnCompleted",
    "StudentTurnFailClosed",
    "StudentTurnResult",
    "StudentTurnSafetyUnavailable",
    "StudentTurnSubjectUnresolved",
    "build_student_turn",
]


class StudentTurn:
    """Run one inbound student interaction: session lifecycle plus turn_graph."""

    def __init__(self, runner: SessionTurnRunner) -> None:
        self._runner = runner

    async def __call__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> StudentTurnResult:
        """Classify safety, route agents, publish fragments, and persist session STM."""
        return await self._runner(
            turn_context=turn_context,
            publish_target=publish_target,
            content_origin_visibility=content_origin_visibility,
        )


def build_student_turn(
    *,
    saver: BaseCheckpointSaver[Any],
    session_memory: SessionMemory,
    session_lifecycle: SessionLifecycle,
    safety_classifier: SafetyClassifier,
    a1: A1Coordinator,
    output_policy: OutputPolicy,
    outbound_dispatcher: OutboundDispatcher,
    specialists: SpecialistRegistry | None = None,
    crisis_escalation: CrisisEscalation | None = None,
    assistance_mode_resolver: AssistanceModeResolver | None = None,
    now: Callable[[], datetime] | None = None,
) -> StudentTurn:
    """Build the student_turn facade over a compiled graph and session wrapper."""
    runner = SessionTurnRunner(
        graph=build_turn_graph(saver),
        session_memory=session_memory,
        session_lifecycle=session_lifecycle,
        safety_classifier=safety_classifier,
        a1=a1,
        output_policy=output_policy,
        outbound_dispatcher=outbound_dispatcher,
        specialists=specialists,
        crisis_escalation=crisis_escalation,
        assistance_mode_resolver=assistance_mode_resolver,
        now=now,
    )
    return StudentTurn(runner)
