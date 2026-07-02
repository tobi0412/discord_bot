"""Student turn pipeline — parallel safety and agent routing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from discord_bot.application.agents.a1_coordinator import A1Coordinator
from discord_bot.application.pipeline.agent_routing import (
    AgentRoutingBoundary,
    AgentRoutingDecomposition,
    AgentRoutingDirect,
    AgentRoutingResult,
    route_agent_turn,
    stub_sub_task_reply,
)
from discord_bot.application.publishing.publish_fragment import (
    PublishFragmentResult,
    publish_fragment,
)
from discord_bot.domain.models import (
    ActiveSpecialist,
    CrisisLevel,
    OriginVisibility,
    SpecialistReply,
    SpecialistSubTask,
    StmSnapshot,
    SubjectId,
    TurnContext,
    UserId,
)
from discord_bot.domain.ports.memory_store import MemoryStore
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher, PublishTarget
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassificationUnavailable,
    SafetyClassifier,
)


@dataclass(frozen=True, slots=True)
class StudentTurnCompleted:
    """Turn finished with routing and publish attempts."""

    crisis_level: CrisisLevel
    sub_tasks: tuple[SpecialistSubTask, ...]
    publish_results: tuple[PublishFragmentResult, ...]
    active_specialist: ActiveSpecialist | None


@dataclass(frozen=True, slots=True)
class StudentTurnSafetyUnavailable:
    """SafetyClassifier could not run; fail closed with no publish."""

    sub_tasks: tuple[SpecialistSubTask, ...]


@dataclass(frozen=True, slots=True)
class StudentTurnSubjectUnresolved:
    """Turn cannot run without a resolved subject_id."""


StudentTurnResult = (
    StudentTurnCompleted | StudentTurnSafetyUnavailable | StudentTurnSubjectUnresolved
)


def student_turn(
    *,
    turn_context: TurnContext,
    publish_target: PublishTarget,
    content_origin_visibility: OriginVisibility,
    safety_classifier: SafetyClassifier,
    a1: A1Coordinator,
    memory_store: MemoryStore,
    output_policy: OutputPolicy,
    outbound_dispatcher: OutboundDispatcher,
) -> StudentTurnResult:
    """Classify safety, route agents, publish stub fragments, and persist STM."""
    if turn_context.subject_id is None:
        return StudentTurnSubjectUnresolved()

    subject_id = turn_context.subject_id
    user_id = turn_context.user_id
    stm = _load_stm(memory_store, user_id=user_id, subject_id=subject_id, turn_context=turn_context)
    context_with_stm = _with_stm(turn_context, stm)

    safety_result = safety_classifier.classify(message=turn_context.message)
    routing_result = route_agent_turn(turn_context=context_with_stm, a1=a1)

    sub_tasks, fragments, proposed_specialist = _fragments_from_routing(routing_result)

    if isinstance(safety_result, SafetyClassificationUnavailable):
        return StudentTurnSafetyUnavailable(sub_tasks=sub_tasks)

    crisis_level = safety_result.crisis_level
    publish_results = tuple(
        publish_fragment(
            fragment=fragment,
            inbound_message=turn_context.message,
            subject_id=subject_id,
            user_id=user_id,
            content_origin_visibility=content_origin_visibility,
            publish_target=publish_target,
            crisis_level=crisis_level,
            output_policy=output_policy,
            outbound_dispatcher=outbound_dispatcher,
        )
        for fragment in fragments
    )

    updated_specialist = _resolve_active_specialist(
        routing_result=routing_result,
        proposed_specialist=proposed_specialist,
        current=stm.active_specialist,
    )
    memory_store.save_stm(
        user_id=user_id,
        subject_id=subject_id,
        snapshot=StmSnapshot(
            subject_id=subject_id,
            active_intent=stm.active_intent,
            last_turn_at=datetime.now(UTC),
            confidence=stm.confidence,
            active_specialist=updated_specialist,
        ),
    )

    return StudentTurnCompleted(
        crisis_level=crisis_level,
        sub_tasks=sub_tasks,
        publish_results=publish_results,
        active_specialist=updated_specialist,
    )


def _load_stm(
    memory_store: MemoryStore,
    *,
    user_id: UserId,
    subject_id: SubjectId,
    turn_context: TurnContext,
) -> StmSnapshot:
    loaded = memory_store.load_stm(user_id=user_id, subject_id=subject_id)
    if loaded is not None:
        return loaded
    if turn_context.stm is not None:
        return turn_context.stm
    return StmSnapshot(
        subject_id=subject_id,
        active_intent=None,
        last_turn_at=None,
        confidence=None,
        active_specialist=None,
    )


def _with_stm(turn_context: TurnContext, stm: StmSnapshot) -> TurnContext:
    return TurnContext(
        subject_id=turn_context.subject_id,
        user_id=turn_context.user_id,
        message=turn_context.message,
        origin_visibility=turn_context.origin_visibility,
        role=turn_context.role,
        channel=turn_context.channel,
        validated_code=turn_context.validated_code,
        stm=stm,
    )


def _fragments_from_routing(
    routing_result: AgentRoutingResult,
) -> tuple[tuple[SpecialistSubTask, ...], tuple[SpecialistReply, ...], ActiveSpecialist | None]:
    if isinstance(routing_result, AgentRoutingDecomposition):
        return (
            routing_result.sub_tasks,
            tuple(stub_sub_task_reply(task) for task in routing_result.sub_tasks),
            routing_result.proposed_active_specialist,
        )
    if isinstance(routing_result, AgentRoutingBoundary):
        return ((), (routing_result.reply,), None)
    return ((), (routing_result.reply,), routing_result.specialist)


def _resolve_active_specialist(
    *,
    routing_result: AgentRoutingResult,
    proposed_specialist: ActiveSpecialist | None,
    current: ActiveSpecialist | None,
) -> ActiveSpecialist | None:
    if isinstance(routing_result, AgentRoutingDirect):
        return routing_result.specialist
    return proposed_specialist if proposed_specialist is not None else current
