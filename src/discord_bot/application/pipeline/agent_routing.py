"""Agent routing — A1 entry or direct active_specialist."""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.application.agents.a1_coordinator import (
    A1BoundaryReply,
    A1Coordinator,
)
from discord_bot.domain.models import (
    ActiveSpecialist,
    SpecialistReply,
    SpecialistSubTask,
    TurnContext,
)


@dataclass(frozen=True, slots=True)
class AgentRoutingDecomposition:
    """A1 produced parallel specialist sub-tasks."""

    sub_tasks: tuple[SpecialistSubTask, ...]
    proposed_active_specialist: ActiveSpecialist


@dataclass(frozen=True, slots=True)
class AgentRoutingBoundary:
    """A1 could not route to a specialist."""

    reply: SpecialistReply


@dataclass(frozen=True, slots=True)
class AgentRoutingDirect:
    """Continuing conversation routed directly to active_specialist."""

    specialist: ActiveSpecialist
    task: SpecialistSubTask


AgentRoutingResult = AgentRoutingDecomposition | AgentRoutingBoundary | AgentRoutingDirect


async def route_agent_turn(*, turn_context: TurnContext, a1: A1Coordinator) -> AgentRoutingResult:
    """Route to A1 or directly to the active specialist."""
    stm = turn_context.stm
    if (
        stm is not None
        and (specialist := stm.active_specialist) is not None
        and not a1.requires_handoff(active=specialist, message=turn_context.message)
    ):
        return AgentRoutingDirect(
            specialist=specialist,
            task=SpecialistSubTask(target=specialist, message=turn_context.message),
        )

    return await route_via_a1(message=turn_context.message, a1=a1)


async def route_via_a1(
    *,
    message: str,
    a1: A1Coordinator,
) -> AgentRoutingDecomposition | AgentRoutingBoundary:
    """Route one message through full A1 classification, skipping the direct path."""
    a1_result = await a1.route(message=message)
    if isinstance(a1_result, A1BoundaryReply):
        return AgentRoutingBoundary(reply=a1_result.reply)
    return AgentRoutingDecomposition(
        sub_tasks=a1_result.sub_tasks,
        proposed_active_specialist=a1_result.proposed_active_specialist,
    )
