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
    reply: SpecialistReply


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
            reply=_stub_specialist_reply(specialist, turn_context.message),
        )

    a1_result = await a1.route(message=turn_context.message)
    if isinstance(a1_result, A1BoundaryReply):
        return AgentRoutingBoundary(reply=a1_result.reply)
    return AgentRoutingDecomposition(
        sub_tasks=a1_result.sub_tasks,
        proposed_active_specialist=a1_result.proposed_active_specialist,
    )


def _stub_specialist_reply(specialist: ActiveSpecialist, message: str) -> SpecialistReply:
    return SpecialistReply(
        body=f"[{specialist.value} stub] {message}",
        handoff_required=False,
    )


def stub_sub_task_reply(task: SpecialistSubTask) -> SpecialistReply:
    """Placeholder specialist fragment for a routed sub-task."""
    return _stub_specialist_reply(task.target, task.message)
