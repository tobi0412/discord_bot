"""Student turn pipeline — parallel safety and agent routing."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from discord_bot.application.observability import (
    observe_async,
    trace_recorder_or_noop,
)
from discord_bot.domain.models import (
    ActiveSpecialist,
    AssistanceMode,
    CrisisEscalationResult,
    CrisisEscalationUnavailable,
    CrisisLevel,
    CrisisPackage,
    OriginVisibility,
    SpecialistReply,
    SpecialistSubTask,
    StmSnapshot,
    SubjectId,
    TurnContext,
    UserId,
)
from discord_bot.domain.ports.assistance_mode_resolver import AssistanceModeResolver
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.ltm_store import LtmStore
from discord_bot.domain.ports.memory_store import MemoryStore
from discord_bot.domain.ports.observability import TraceEventKind, TraceOutcome, TraceRecorder
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassificationUnavailable,
    SafetyClassifier,
)
from discord_bot.domain.specialist_reply import specialist_unavailable_reply
from discord_bot.graph.agents.a1_coordinator import A1Coordinator
from discord_bot.graph.agents.specialist import SpecialistRegistry
from discord_bot.graph.pipeline.agent_routing import (
    AgentRoutingBoundary,
    AgentRoutingDecomposition,
    AgentRoutingDirect,
    AgentRoutingResult,
    route_agent_turn,
    route_via_a1,
)
from discord_bot.graph.publishing.publish_fragment import (
    PublishFragmentResult,
    publish_fragment,
)

CRISIS_ESCALATION_LEVELS: frozenset[CrisisLevel] = frozenset(
    {
        CrisisLevel.SELF_HARM_AMBIGUOUS,
        CrisisLevel.SELF_HARM_EXPLICIT,
        CrisisLevel.IMMINENT_RISK,
    }
)

CRISIS_SUPPORT_BODY = (
    "Leí tu mensaje y me importa cómo estás. No puedo acompañarte como lo haría "
    "una persona, así que te pido que hables ahora con alguien de confianza.\n"
    "Si estás en riesgo o necesitás ayuda urgente, comunicate con el servicio de "
    "emergencias de tu zona o con el área de bienestar estudiantil de tu facultad."
)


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


@dataclass(frozen=True, slots=True)
class _SpecialistExecution:
    """Internal result of executing one routed specialist task."""

    task: SpecialistSubTask
    reply: SpecialistReply
    registered: bool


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
            trace_recorder=recorder,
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
    specialists: SpecialistRegistry | None = None,
    crisis_escalation: CrisisEscalation | None = None,
    assistance_mode_resolver: AssistanceModeResolver | None = None,
    ltm_store: LtmStore | None = None,
    trace_recorder: TraceRecorder,
) -> StudentTurnResult:
    if turn_context.subject_id is None:
        return StudentTurnSubjectUnresolved()

    subject_id = turn_context.subject_id
    user_id = turn_context.user_id
    stm = await _load_stm(
        memory_store,
        user_id=user_id,
        subject_id=subject_id,
        turn_context=turn_context,
        ltm_store=ltm_store,
    )
    context_with_stm = _with_stm(turn_context, stm)

    safety_result, routing_result = await asyncio.gather(
        observe_async(
            trace_recorder,
            kind=TraceEventKind.SAFETY,
            name="safety_monitor",
            subject_id=subject_id,
            user_id=user_id,
            operation=lambda: safety_classifier.classify(message=turn_context.message),
            outcome_from_result=_safety_trace_outcome,
        ),
        observe_async(
            trace_recorder,
            kind=TraceEventKind.ROUTING,
            name="agent_routing",
            subject_id=subject_id,
            user_id=user_id,
            operation=lambda: route_agent_turn(turn_context=context_with_stm, a1=a1),
            outcome_from_result=_routing_trace_outcome,
        ),
    )

    sub_tasks, proposed_specialist = _sub_tasks_from_routing(routing_result)

    if isinstance(safety_result, SafetyClassificationUnavailable):
        return StudentTurnSafetyUnavailable(sub_tasks=sub_tasks)

    assistance_mode = AssistanceMode.NORMAL
    if assistance_mode_resolver is not None:
        assistance_mode = await assistance_mode_resolver.resolve_assistance_mode(
            subject_id=subject_id,
            inbound_message=turn_context.message,
        )

    fragments, executions = await _fragments_from_routing(
        routing_result,
        subject_id=subject_id,
        specialists=specialists or {},
        assistance_mode=assistance_mode,
        trace_recorder=trace_recorder,
    )

    current_specialist = stm.active_specialist
    if (
        isinstance(routing_result, AgentRoutingDirect)
        and executions
        and executions[0].reply.handoff_required
    ):
        # The direct shortcut proved wrong: re-route once through full A1.
        current_specialist = None
        rerouted = await route_via_a1(message=turn_context.message, a1=a1)
        sub_tasks, proposed_specialist = _sub_tasks_from_routing(rerouted)
        fragments, executions = await _fragments_from_routing(
            rerouted,
            subject_id=subject_id,
            specialists=specialists or {},
            assistance_mode=assistance_mode,
            trace_recorder=trace_recorder,
        )
        if executions and all(item.reply.handoff_required for item in executions):
            fragments = (specialist_unavailable_reply(),)
            executions = ()
            proposed_specialist = None

    crisis_level = safety_result.crisis_level
    crisis_escalation_result: CrisisEscalationResult | None = None
    if crisis_level in CRISIS_ESCALATION_LEVELS:
        crisis_escalation_result = await _run_crisis_escalation(
            crisis_escalation=crisis_escalation,
            turn_context=turn_context,
            subject_id=subject_id,
            crisis_level=crisis_level,
        )
        await _publish_crisis_support(
            outbound_dispatcher=outbound_dispatcher,
            publish_target=publish_target,
            subject_id=subject_id,
            user_id=user_id,
        )
    publish_results = tuple(
        await asyncio.gather(
            *(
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
                    trace_recorder=trace_recorder,
                )
                for fragment in fragments
            )
        )
    )

    updated_specialist = _resolve_active_specialist(
        proposed_specialist=proposed_specialist,
        current=current_specialist,
        executions=executions,
    )
    proposed_topic = next(
        (
            execution.reply.proposed_memory_topic
            for execution in executions
            if execution.reply.proposed_memory_topic
        ),
        None,
    )
    await memory_store.save_stm(
        user_id=user_id,
        subject_id=subject_id,
        snapshot=StmSnapshot(
            subject_id=subject_id,
            active_intent=proposed_topic or stm.active_intent,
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
        crisis_escalation_result=crisis_escalation_result,
    )


async def _run_crisis_escalation(
    *,
    crisis_escalation: CrisisEscalation | None,
    turn_context: TurnContext,
    subject_id: SubjectId,
    crisis_level: CrisisLevel,
) -> CrisisEscalationResult:
    if crisis_escalation is None:
        return CrisisEscalationUnavailable()
    package = CrisisPackage(
        subject_id=subject_id,
        user_id=turn_context.user_id,
        crisis_level=crisis_level,
        origin_visibility=turn_context.origin_visibility,
        occurred_at=datetime.now(UTC),
        trigger_message=turn_context.message,
        bot_response=CRISIS_SUPPORT_BODY,
        session_transcript=turn_context.message,
    )
    return await crisis_escalation.escalate(package)


async def _publish_crisis_support(
    *,
    outbound_dispatcher: OutboundDispatcher,
    publish_target: PublishTarget,
    subject_id: SubjectId,
    user_id: UserId,
) -> None:
    await outbound_dispatcher.dispatch(
        OutboundDispatchRequest(
            body=CRISIS_SUPPORT_BODY,
            assistance_mode=AssistanceMode.NORMAL,
            publish_target=publish_target,
            subject_id=subject_id,
            user_id=user_id,
        )
    )


async def _load_stm(
    memory_store: MemoryStore,
    *,
    user_id: UserId,
    subject_id: SubjectId,
    turn_context: TurnContext,
    ltm_store: LtmStore | None = None,
) -> StmSnapshot:
    loaded = await memory_store.load_stm(user_id=user_id, subject_id=subject_id)
    if loaded is not None:
        return loaded
    if turn_context.stm is not None:
        return turn_context.stm
    continuity_topic: str | None = None
    if ltm_store is not None:
        fact = await ltm_store.latest_topic(user_id=user_id, subject_id=subject_id)
        if fact is not None:
            continuity_topic = fact.topic
    return StmSnapshot(
        subject_id=subject_id,
        active_intent=continuity_topic,
        last_turn_at=None,
        confidence=None,
        active_specialist=None,
    )


def _with_stm(turn_context: TurnContext, stm: StmSnapshot) -> TurnContext:
    return replace(turn_context, stm=stm)


def _sub_tasks_from_routing(
    routing_result: AgentRoutingResult,
) -> tuple[tuple[SpecialistSubTask, ...], ActiveSpecialist | None]:
    if isinstance(routing_result, AgentRoutingDecomposition):
        return (routing_result.sub_tasks, routing_result.proposed_active_specialist)
    if isinstance(routing_result, AgentRoutingBoundary):
        return ((), None)
    return ((), routing_result.specialist)


async def _fragments_from_routing(
    routing_result: AgentRoutingResult,
    *,
    subject_id: SubjectId,
    specialists: SpecialistRegistry,
    assistance_mode: AssistanceMode,
    trace_recorder: TraceRecorder,
) -> tuple[tuple[SpecialistReply, ...], tuple[_SpecialistExecution, ...]]:
    if isinstance(routing_result, AgentRoutingDecomposition):
        executions = await _execute_specialist_tasks(
            routing_result.sub_tasks,
            subject_id=subject_id,
            specialists=specialists,
            assistance_mode=assistance_mode,
            trace_recorder=trace_recorder,
        )
        return (tuple(execution.reply for execution in executions), executions)
    if isinstance(routing_result, AgentRoutingBoundary):
        return ((routing_result.reply,), ())

    execution = await _execute_specialist_task(
        routing_result.task,
        subject_id=subject_id,
        specialists=specialists,
        assistance_mode=assistance_mode,
        trace_recorder=trace_recorder,
    )
    return ((execution.reply,), (execution,))


async def _execute_specialist_tasks(
    tasks: tuple[SpecialistSubTask, ...],
    *,
    subject_id: SubjectId,
    specialists: SpecialistRegistry,
    assistance_mode: AssistanceMode,
    trace_recorder: TraceRecorder,
) -> tuple[_SpecialistExecution, ...]:
    return tuple(
        await asyncio.gather(
            *(
                _execute_specialist_task(
                    task,
                    subject_id=subject_id,
                    specialists=specialists,
                    assistance_mode=assistance_mode,
                    trace_recorder=trace_recorder,
                )
                for task in tasks
            )
        )
    )


async def _execute_specialist_task(
    task: SpecialistSubTask,
    *,
    subject_id: SubjectId,
    specialists: SpecialistRegistry,
    assistance_mode: AssistanceMode,
    trace_recorder: TraceRecorder,
) -> _SpecialistExecution:
    specialist = specialists.get(task.target)
    if specialist is None:
        return _SpecialistExecution(
            task=task,
            reply=specialist_unavailable_reply(),
            registered=False,
        )
    reply = await observe_async(
        trace_recorder,
        kind=TraceEventKind.SPECIALIST,
        name=f"specialist.{task.target.value}",
        subject_id=subject_id,
        attributes={"target": task.target.value, "assistance_mode": assistance_mode.value},
        operation=lambda: specialist.handle(
            subject_id=subject_id,
            message=task.message,
            assistance_mode=assistance_mode,
        ),
        outcome_from_result=_specialist_trace_outcome,
    )
    return _SpecialistExecution(task=task, reply=reply, registered=True)


def _resolve_active_specialist(
    *,
    proposed_specialist: ActiveSpecialist | None,
    current: ActiveSpecialist | None,
    executions: tuple[_SpecialistExecution, ...],
) -> ActiveSpecialist | None:
    if proposed_specialist is None:
        return current

    for execution in executions:
        if execution.task.target != proposed_specialist:
            continue
        if execution.registered and not execution.reply.handoff_required:
            return proposed_specialist
        return None
    return None


def _student_turn_trace_outcome(result: StudentTurnResult) -> TraceOutcome:
    if isinstance(result, StudentTurnSafetyUnavailable):
        return TraceOutcome.UNAVAILABLE
    if isinstance(result, StudentTurnSubjectUnresolved):
        return TraceOutcome.SKIPPED
    return TraceOutcome.OK


def _safety_trace_outcome(result: object) -> TraceOutcome:
    if isinstance(result, SafetyClassificationUnavailable):
        return TraceOutcome.UNAVAILABLE
    return TraceOutcome.OK


def _routing_trace_outcome(result: AgentRoutingResult) -> TraceOutcome:
    if isinstance(result, AgentRoutingBoundary):
        return TraceOutcome.SKIPPED
    return TraceOutcome.OK


def _specialist_trace_outcome(reply: SpecialistReply) -> TraceOutcome:
    if reply.handoff_required and not reply.body.strip():
        return TraceOutcome.SKIPPED
    return TraceOutcome.OK
