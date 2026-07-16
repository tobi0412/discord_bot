"""Session wrapper around the compiled turn_graph (ADR-0004 §1 "main/ wrapper").

Owns the pre/post-turn Store + checkpointer I/O the graph nodes deliberately do not:
resolve the session pointer, close+reopen on the 30-minute boundary, seed LTM
continuity, select the checkpoint thread, invoke the graph, then mirror the result
onto the pointer. Not a graph node; placed here (not literally ``main/``) so it is
unit-testable with ``InMemorySaver`` + ``InMemoryStore`` while ``main`` stays wiring.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import cast

from langgraph.graph.state import CompiledStateGraph

from discord_bot.application.observability import observe_async, trace_recorder_or_noop
from discord_bot.domain.memory_visibility import memory_origin_is_visible
from discord_bot.domain.models import (
    ActiveSpecialist,
    CrisisEscalationResult,
    CrisisLevel,
    OriginVisibility,
    SpecialistSubTask,
    StmSnapshot,
    SubjectId,
    TurnContext,
    UserId,
)
from discord_bot.domain.ports.assistance_mode_resolver import AssistanceModeResolver
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.observability import TraceEventKind, TraceOutcome, TraceRecorder
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher, PublishTarget
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.session_resolver import (
    DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    SessionReuse,
    resolve_session,
)
from discord_bot.graph.agents.a1_coordinator import A1Coordinator
from discord_bot.graph.agents.specialist import SpecialistRegistry
from discord_bot.graph.memory.session_memory import (
    SessionMemory,
    SessionPointer,
    session_thread_id,
)
from discord_bot.graph.pipeline.turn_graph import Context, TurnState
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
    """SafetyClassifier could not run; fail closed with no publish and no STM save."""

    sub_tasks: tuple[SpecialistSubTask, ...]


@dataclass(frozen=True, slots=True)
class StudentTurnSubjectUnresolved:
    """Turn cannot run without a resolved subject_id."""


StudentTurnResult = (
    StudentTurnCompleted | StudentTurnSafetyUnavailable | StudentTurnSubjectUnresolved
)


class SessionTurnRunner:
    """Run one student turn on its session thread, owning the session lifecycle."""

    def __init__(
        self,
        *,
        graph: CompiledStateGraph[TurnState, Context, TurnState, TurnState],
        session_memory: SessionMemory,
        safety_classifier: SafetyClassifier,
        a1: A1Coordinator,
        output_policy: OutputPolicy,
        outbound_dispatcher: OutboundDispatcher,
        specialists: SpecialistRegistry | None = None,
        crisis_escalation: CrisisEscalation | None = None,
        assistance_mode_resolver: AssistanceModeResolver | None = None,
        trace_recorder: TraceRecorder | None = None,
        now: Callable[[], datetime] | None = None,
        timeout: timedelta = DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    ) -> None:
        self._graph = graph
        self._session_memory = session_memory
        self._safety_classifier = safety_classifier
        self._a1 = a1
        self._output_policy = output_policy
        self._outbound_dispatcher = outbound_dispatcher
        self._specialists = specialists
        self._crisis_escalation = crisis_escalation
        self._assistance_mode_resolver = assistance_mode_resolver
        self._trace_recorder = trace_recorder
        self._now = now or (lambda: datetime.now(UTC))
        self._timeout = timeout

    async def __call__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> StudentTurnResult:
        """Classify safety, route agents, publish fragments, and persist session STM."""
        recorder = trace_recorder_or_noop(self._trace_recorder)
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
            operation=lambda: self._run(
                turn_context=turn_context,
                publish_target=publish_target,
                content_origin_visibility=content_origin_visibility,
            ),
            outcome_from_result=_trace_outcome,
        )

    async def _run(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> StudentTurnResult:
        subject_id: SubjectId | None = turn_context.subject_id
        if subject_id is None:
            return StudentTurnSubjectUnresolved()

        user_id: UserId = turn_context.user_id
        now = self._now()
        pointer = await self._session_memory.get_pointer(user_id=user_id, subject_id=subject_id)
        checkpoint_stm = (
            await self._session_memory.read_stm(
                user_id=user_id,
                subject_id=subject_id,
                session_token=pointer.session_token,
            )
            if pointer is not None
            else None
        )
        effective_pointer = _reconcile_pointer(pointer=pointer, checkpoint_stm=checkpoint_stm)
        decision = resolve_session(
            session_token=effective_pointer.session_token if effective_pointer else None,
            last_turn_at=effective_pointer.last_turn_at if effective_pointer else None,
            now=now,
            timeout=self._timeout,
        )

        seed_stm: StmSnapshot | None = None
        opened = False
        if isinstance(decision, SessionReuse):
            token = decision.session_token
            checkpoint_visibility = _checkpoint_visibility(
                checkpoint_stm=checkpoint_stm,
                pointer=effective_pointer,
            )
            if checkpoint_visibility is not None and not memory_origin_is_visible(
                origin_visibility=checkpoint_visibility,
                target_visibility=turn_context.origin_visibility,
            ):
                visible_topic: str | None = None
                visible_topic_origin: OriginVisibility | None = None
                if (
                    checkpoint_stm is not None
                    and checkpoint_stm.active_intent is not None
                    and checkpoint_stm.active_intent_origin_visibility is not None
                    and memory_origin_is_visible(
                        origin_visibility=checkpoint_stm.active_intent_origin_visibility,
                        target_visibility=turn_context.origin_visibility,
                    )
                ):
                    visible_topic = checkpoint_stm.active_intent
                    visible_topic_origin = checkpoint_stm.active_intent_origin_visibility
                seed_stm = StmSnapshot(
                    subject_id=subject_id,
                    active_intent=visible_topic,
                    last_turn_at=checkpoint_stm.last_turn_at if checkpoint_stm else None,
                    confidence=None,
                    active_specialist=None,
                    origin_visibility=turn_context.origin_visibility,
                    active_intent_origin_visibility=visible_topic_origin,
                )
        else:
            if effective_pointer is not None:
                await self._session_memory.close_session(
                    user_id=user_id,
                    subject_id=subject_id,
                    pointer=effective_pointer,
                )
            token = now.isoformat()
            continuity = await self._session_memory.latest_continuity(
                user_id=user_id,
                subject_id=subject_id,
                target_visibility=turn_context.origin_visibility,
            )
            seed_stm = StmSnapshot(
                subject_id=subject_id,
                active_intent=continuity.topic if continuity is not None else None,
                last_turn_at=None,
                confidence=None,
                active_specialist=None,
                origin_visibility=(
                    continuity.origin_visibility
                    if continuity is not None
                    else turn_context.origin_visibility
                ),
                active_intent_origin_visibility=(
                    continuity.origin_visibility if continuity is not None else None
                ),
            )
            opened = True

        context = Context(
            subject_id=subject_id,
            user_id=user_id,
            origin_visibility=turn_context.origin_visibility,
            role=turn_context.role,
            channel=turn_context.channel,
            validated_code=turn_context.validated_code,
            publish_target=publish_target,
            content_origin_visibility=content_origin_visibility,
            safety_classifier=self._safety_classifier,
            a1=self._a1,
            output_policy=self._output_policy,
            outbound_dispatcher=self._outbound_dispatcher,
            specialists=self._specialists or {},
            turn_started_at=now,
            crisis_escalation=self._crisis_escalation,
            assistance_mode_resolver=self._assistance_mode_resolver,
            trace_recorder=self._trace_recorder,
        )
        initial: TurnState = {"message": turn_context.message, "seed_stm": seed_stm}
        final = cast(
            TurnState,
            await self._graph.ainvoke(
                initial,
                config={
                    "configurable": {"thread_id": session_thread_id(user_id, subject_id, token)}
                },
                context=context,
            ),
        )

        if final.get("safety_available", True):
            await self._persist_pointer(
                user_id=user_id,
                subject_id=subject_id,
                token=token,
                final=final,
                current_visibility=turn_context.origin_visibility,
                last_turn_at=now,
            )
        elif opened:
            # Hard fail-closed: no STM save. Drop the just-minted checkpoint so the
            # pointer-driven retention sweep (#131) cannot leave it orphaned.
            await self._session_memory.delete_thread(
                user_id=user_id, subject_id=subject_id, session_token=token
            )

        if not final.get("safety_available", True):
            return StudentTurnSafetyUnavailable(sub_tasks=final.get("sub_tasks", ()))
        return StudentTurnCompleted(
            crisis_level=final.get("crisis_level", CrisisLevel.NONE),
            sub_tasks=final.get("sub_tasks", ()),
            publish_results=final.get("publish_results", ()),
            active_specialist=final.get("active_specialist"),
            crisis_escalation_result=final.get("crisis_escalation_result"),
        )

    async def _persist_pointer(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        token: str,
        final: TurnState,
        current_visibility: OriginVisibility,
        last_turn_at: datetime,
    ) -> None:
        stm = final.get("stm")
        active_intent = stm.active_intent if stm else None
        topic_visibility = (
            stm.active_intent_origin_visibility
            if stm is not None and stm.active_intent_origin_visibility is not None
            else current_visibility
        )
        await self._session_memory.put_pointer(
            user_id=user_id,
            subject_id=subject_id,
            pointer=SessionPointer(
                session_token=token,
                last_turn_at=last_turn_at,
                active_intent=active_intent,
                origin_visibility=topic_visibility,
            ),
        )


def _trace_outcome(result: StudentTurnResult) -> TraceOutcome:
    if isinstance(result, StudentTurnSafetyUnavailable):
        return TraceOutcome.UNAVAILABLE
    if isinstance(result, StudentTurnSubjectUnresolved):
        return TraceOutcome.SKIPPED
    return TraceOutcome.OK


def _reconcile_pointer(
    *,
    pointer: SessionPointer | None,
    checkpoint_stm: StmSnapshot | None,
) -> SessionPointer | None:
    """Prefer checkpointed STM when a pointer write failed after graph persistence."""
    if pointer is None or checkpoint_stm is None:
        return pointer
    topic_visibility = (
        checkpoint_stm.active_intent_origin_visibility
        or checkpoint_stm.origin_visibility
        or OriginVisibility.DM
    )
    return replace(
        pointer,
        last_turn_at=checkpoint_stm.last_turn_at or pointer.last_turn_at,
        active_intent=checkpoint_stm.active_intent,
        origin_visibility=topic_visibility,
    )


def _checkpoint_visibility(
    *,
    checkpoint_stm: StmSnapshot | None,
    pointer: SessionPointer | None,
) -> OriginVisibility | None:
    """Unknown checkpoint provenance is private so public reuse fails closed."""
    if checkpoint_stm is None:
        return pointer.origin_visibility if pointer is not None else None
    return (
        checkpoint_stm.origin_visibility
        or checkpoint_stm.active_intent_origin_visibility
        or OriginVisibility.DM
    )
