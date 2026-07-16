"""Student turn entry point — builds Runtime[Context] and runs the turn_graph.

Behavior-preserving wrapper over the compiled `turn_graph` (ADR-0004 §1). Keeps
the original `student_turn(...)` signature + `StudentTurnResult` so every caller
and test is unchanged; the orchestration itself now lives in
`graph/pipeline/turn_graph.py`.
"""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.application.observability import observe_async, trace_recorder_or_noop
from discord_bot.domain.models import (
    ActiveSpecialist,
    CrisisEscalationResult,
    CrisisLevel,
    OriginVisibility,
    SpecialistSubTask,
    TurnContext,
)
from discord_bot.domain.ports.assistance_mode_resolver import AssistanceModeResolver
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.ltm_store import LtmStore
from discord_bot.domain.ports.memory_store import MemoryStore
from discord_bot.domain.ports.observability import TraceEventKind, TraceOutcome, TraceRecorder
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher, PublishTarget
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.graph.agents.a1_coordinator import A1Coordinator
from discord_bot.graph.agents.specialist import SpecialistRegistry
from discord_bot.graph.pipeline.turn_graph import Context, TurnState, run_turn
from discord_bot.graph.publishing.publish_fragment import PublishFragmentResult


@dataclass(frozen=True, slots=True)
class StudentTurnCompleted:
    """Turn finished with routing and publish attempts."""

    crisis_level: CrisisLevel
    sub_tasks: tuple[SpecialistSubTask, ...]
    publish_results: tuple[PublishFragmentResult, ...]
    active_specialist: ActiveSpecialist | None
    crisis_escalation_result: CrisisEscalationResult | None = None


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


async def student_turn(
    *,
    turn_context: TurnContext,
    publish_target: PublishTarget,
    content_origin_visibility: OriginVisibility,
    safety_classifier: SafetyClassifier,
    a1: A1Coordinator,
    memory_store: MemoryStore,
    output_policy: OutputPolicy,
    outbound_dispatcher: OutboundDispatcher,
    specialists: SpecialistRegistry | None = None,
    crisis_escalation: CrisisEscalation | None = None,
    assistance_mode_resolver: AssistanceModeResolver | None = None,
    ltm_store: LtmStore | None = None,
    trace_recorder: TraceRecorder | None = None,
) -> StudentTurnResult:
    """Classify safety, route agents, publish specialist fragments, and persist STM."""
    recorder = trace_recorder_or_noop(trace_recorder)
    return await observe_async(
        recorder,
        kind=TraceEventKind.STUDENT_TURN,
        name="student_turn",
        subject_id=turn_context.subject_id,
        user_id=turn_context.user_id,
        attributes={
            "origin_visibility": turn_context.origin_visibility.value,
            "role": turn_context.role.value,
            "has_subject": turn_context.subject_id is not None,
        },
        operation=lambda: _student_turn_impl(
            turn_context=turn_context,
            publish_target=publish_target,
            content_origin_visibility=content_origin_visibility,
            safety_classifier=safety_classifier,
            a1=a1,
            memory_store=memory_store,
            output_policy=output_policy,
            outbound_dispatcher=outbound_dispatcher,
            specialists=specialists,
            crisis_escalation=crisis_escalation,
            assistance_mode_resolver=assistance_mode_resolver,
            ltm_store=ltm_store,
            trace_recorder=trace_recorder,
        ),
        outcome_from_result=_student_turn_trace_outcome,
    )


async def _student_turn_impl(
    *,
    turn_context: TurnContext,
    publish_target: PublishTarget,
    content_origin_visibility: OriginVisibility,
    safety_classifier: SafetyClassifier,
    a1: A1Coordinator,
    memory_store: MemoryStore,
    output_policy: OutputPolicy,
    outbound_dispatcher: OutboundDispatcher,
    specialists: SpecialistRegistry | None,
    crisis_escalation: CrisisEscalation | None,
    assistance_mode_resolver: AssistanceModeResolver | None,
    ltm_store: LtmStore | None,
    trace_recorder: TraceRecorder | None,
) -> StudentTurnResult:
    if turn_context.subject_id is None:
        return StudentTurnSubjectUnresolved()

    context = Context(
        subject_id=turn_context.subject_id,
        user_id=turn_context.user_id,
        origin_visibility=turn_context.origin_visibility,
        role=turn_context.role,
        channel=turn_context.channel,
        validated_code=turn_context.validated_code,
        publish_target=publish_target,
        content_origin_visibility=content_origin_visibility,
        safety_classifier=safety_classifier,
        a1=a1,
        memory_store=memory_store,
        output_policy=output_policy,
        outbound_dispatcher=outbound_dispatcher,
        specialists=specialists or {},
        crisis_escalation=crisis_escalation,
        assistance_mode_resolver=assistance_mode_resolver,
        ltm_store=ltm_store,
        trace_recorder=trace_recorder,
    )
    initial: TurnState = {"message": turn_context.message, "seed_stm": turn_context.stm}
    final = await run_turn(initial, context)

    if not final.get("safety_available", True):
        return StudentTurnSafetyUnavailable(sub_tasks=final.get("sub_tasks", ()))
    return StudentTurnCompleted(
        crisis_level=final.get("crisis_level", CrisisLevel.NONE),
        sub_tasks=final.get("sub_tasks", ()),
        publish_results=final.get("publish_results", ()),
        active_specialist=final.get("active_specialist"),
        crisis_escalation_result=final.get("crisis_escalation_result"),
    )


def _student_turn_trace_outcome(result: StudentTurnResult) -> TraceOutcome:
    if isinstance(result, StudentTurnSafetyUnavailable):
        return TraceOutcome.UNAVAILABLE
    if isinstance(result, StudentTurnSubjectUnresolved):
        return TraceOutcome.SKIPPED
    return TraceOutcome.OK
