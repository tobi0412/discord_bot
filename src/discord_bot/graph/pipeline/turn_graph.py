"""Compiled LangGraph StateGraph for the student turn (ADR-0004 §1).

Behavior-preserving relocation of the former `student_turn` pipeline: nodes run
the existing agents with today's hand-parsed JSON (native tool-calling arrives in
#126/#127). Isolation keys + injected ports ride `Runtime[Context]` (never
checkpointed, never model-supplied); `TurnState` carries per-turn scratch plus the
durable STM snapshot. `MemoryStore` stays the STM authority for this slice (#128
migrates STM onto the checkpointer).
"""

from __future__ import annotations

import contextlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict, cast
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Send

from discord_bot.application.observability import observe_async, trace_recorder_or_noop
from discord_bot.domain.models import (
    ActiveSpecialist,
    AssistanceMode,
    ChannelMetadata,
    CrisisEscalationResult,
    CrisisEscalationUnavailable,
    CrisisLevel,
    CrisisPackage,
    OriginVisibility,
    ParticipantRole,
    SpecialistReply,
    SpecialistSubTask,
    StmSnapshot,
    SubjectId,
    UserId,
    ValidatedCode,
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
from discord_bot.graph.agents.a1_coordinator import A1BoundaryReply, A1Coordinator
from discord_bot.graph.agents.specialist import SpecialistRegistry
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

_EXECUTIONS_RESET = "__executions_reset__"


# --- routing taxonomy (absorbed from the deleted agent_routing.py) ----------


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


@dataclass(frozen=True, slots=True)
class SpecialistExecution:
    """Result of executing one routed specialist task."""

    task: SpecialistSubTask
    reply: SpecialistReply
    registered: bool


async def route_via_a1(
    *, message: str, a1: A1Coordinator
) -> AgentRoutingDecomposition | AgentRoutingBoundary:
    """Route one message through full A1 classification, skipping the direct path."""
    a1_result = await a1.route(message=message)
    if isinstance(a1_result, A1BoundaryReply):
        return AgentRoutingBoundary(reply=a1_result.reply)
    return AgentRoutingDecomposition(
        sub_tasks=a1_result.sub_tasks,
        proposed_active_specialist=a1_result.proposed_active_specialist,
    )


async def _route_first_pass(
    *, stm: StmSnapshot | None, message: str, a1: A1Coordinator
) -> AgentRoutingResult:
    if (
        stm is not None
        and (specialist := stm.active_specialist) is not None
        and not a1.requires_handoff(active=specialist, message=message)
    ):
        return AgentRoutingDirect(
            specialist=specialist,
            task=SpecialistSubTask(target=specialist, message=message),
        )
    return await route_via_a1(message=message, a1=a1)


def _sub_tasks_from_routing(
    routing: AgentRoutingResult,
) -> tuple[tuple[SpecialistSubTask, ...], ActiveSpecialist | None]:
    """Reported sub_tasks (empty for a direct route / boundary) + proposed specialist."""
    if isinstance(routing, AgentRoutingDecomposition):
        return (routing.sub_tasks, routing.proposed_active_specialist)
    if isinstance(routing, AgentRoutingBoundary):
        return ((), None)
    return ((), routing.specialist)


def _worker_tasks_from_routing(routing: AgentRoutingResult) -> tuple[SpecialistSubTask, ...]:
    """Tasks to actually execute — the direct task for a direct route (reported as none)."""
    if isinstance(routing, AgentRoutingDecomposition):
        return routing.sub_tasks
    if isinstance(routing, AgentRoutingDirect):
        return (routing.task,)
    return ()


def _resolve_active_specialist(
    *,
    proposed_specialist: ActiveSpecialist | None,
    current: ActiveSpecialist | None,
    executions: Sequence[SpecialistExecution],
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


# --- Runtime context (injected per invoke; never checkpointed) --------------


@dataclass(frozen=True, slots=True)
class Context:
    """Isolation keys, per-turn immutables, and injected ports (ADR-0004 §5)."""

    subject_id: SubjectId
    user_id: UserId
    origin_visibility: OriginVisibility
    role: ParticipantRole
    channel: ChannelMetadata | None
    validated_code: ValidatedCode | None
    publish_target: PublishTarget
    content_origin_visibility: OriginVisibility
    safety_classifier: SafetyClassifier
    a1: A1Coordinator
    memory_store: MemoryStore
    output_policy: OutputPolicy
    outbound_dispatcher: OutboundDispatcher
    specialists: SpecialistRegistry
    crisis_escalation: CrisisEscalation | None = None
    assistance_mode_resolver: AssistanceModeResolver | None = None
    ltm_store: LtmStore | None = None
    trace_recorder: TraceRecorder | None = None


# --- state ------------------------------------------------------------------


def _merge_executions(
    current: tuple[SpecialistExecution, ...],
    update: tuple[SpecialistExecution, ...] | str,
) -> tuple[SpecialistExecution, ...]:
    """Append fan-out executions; a str sentinel resets the channel to empty."""
    if isinstance(update, str):
        return ()
    return (*current, *update)


class TurnState(TypedDict, total=False):
    """Per-turn scratch + durable STM snapshot; checkpointed."""

    # per-turn scratch (reset by begin_turn)
    message: str
    seed_stm: StmSnapshot | None
    safety_available: bool
    crisis_level: CrisisLevel
    routing: AgentRoutingResult | None
    sub_tasks: tuple[SpecialistSubTask, ...]
    worker_tasks: tuple[SpecialistSubTask, ...]
    proposed_specialist: ActiveSpecialist | None
    assistance_mode: AssistanceMode | None
    executions: Annotated[tuple[SpecialistExecution, ...], _merge_executions]
    fragments: tuple[SpecialistReply, ...]
    rerouted: bool
    crisis_escalation_result: CrisisEscalationResult | None
    publish_results: tuple[PublishFragmentResult, ...]
    active_specialist: ActiveSpecialist | None
    # durable STM (exempt from the begin_turn scrub)
    stm: StmSnapshot | None


class _WorkerInput(TypedDict):
    """Payload delivered to a worker node via `Send`."""

    task: SpecialistSubTask
    assistance_mode: AssistanceMode


# --- nodes ------------------------------------------------------------------


async def _load_stm(
    *,
    memory_store: MemoryStore,
    user_id: UserId,
    subject_id: SubjectId,
    seed_stm: StmSnapshot | None,
    ltm_store: LtmStore | None,
) -> StmSnapshot:
    loaded = await memory_store.load_stm(user_id=user_id, subject_id=subject_id)
    if loaded is not None:
        return loaded
    if seed_stm is not None:
        return seed_stm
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


async def begin_turn(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Load STM (MemoryStore authority + LTM fallback) and scrub per-turn scratch."""
    ctx = runtime.context
    stm = await _load_stm(
        memory_store=ctx.memory_store,
        user_id=ctx.user_id,
        subject_id=ctx.subject_id,
        seed_stm=state.get("seed_stm"),
        ltm_store=ctx.ltm_store,
    )
    return {
        "stm": stm,
        "safety_available": True,
        "crisis_level": CrisisLevel.NONE,
        "routing": None,
        "sub_tasks": (),
        "worker_tasks": (),
        "proposed_specialist": None,
        "assistance_mode": None,
        "executions": _EXECUTIONS_RESET,
        "fragments": (),
        "rerouted": False,
        "crisis_escalation_result": None,
        "publish_results": (),
        "active_specialist": None,
    }


async def safety_node(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Classify safety in parallel with routing."""
    ctx = runtime.context
    recorder = trace_recorder_or_noop(ctx.trace_recorder)
    result = await observe_async(
        recorder,
        kind=TraceEventKind.SAFETY,
        name="safety_monitor",
        subject_id=ctx.subject_id,
        user_id=ctx.user_id,
        operation=lambda: ctx.safety_classifier.classify(message=state["message"]),
        outcome_from_result=_safety_trace_outcome,
    )
    if isinstance(result, SafetyClassificationUnavailable):
        return {"safety_available": False, "crisis_level": CrisisLevel.NONE}
    return {"safety_available": True, "crisis_level": result.crisis_level}


async def a1_router(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Route to A1 or the active specialist (first pass); full A1 on the reroute pass."""
    ctx = runtime.context
    recorder = trace_recorder_or_noop(ctx.trace_recorder)
    message = state["message"]
    rerouted = state.get("rerouted", False)

    async def _op() -> AgentRoutingResult:
        if rerouted:
            return await route_via_a1(message=message, a1=ctx.a1)
        return await _route_first_pass(stm=state.get("stm"), message=message, a1=ctx.a1)

    routing = await observe_async(
        recorder,
        kind=TraceEventKind.ROUTING,
        name="agent_routing",
        subject_id=ctx.subject_id,
        user_id=ctx.user_id,
        operation=_op,
        outcome_from_result=_routing_trace_outcome,
    )
    sub_tasks, proposed = _sub_tasks_from_routing(routing)
    updates: dict[str, Any] = {
        "routing": routing,
        "sub_tasks": sub_tasks,
        "worker_tasks": _worker_tasks_from_routing(routing),
        "proposed_specialist": proposed,
    }
    if isinstance(routing, AgentRoutingBoundary):
        updates["fragments"] = (routing.reply,)
    return updates


def gate_route(state: TurnState) -> str:
    """Join safety ∥ routing; hard-stop before workers when safety is unavailable."""
    return "assistance" if state.get("safety_available", True) else END


async def assistance(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Resolve assistance_mode once (idempotent across the reroute loop)."""
    if state.get("assistance_mode") is not None:
        return {}
    resolver = runtime.context.assistance_mode_resolver
    if resolver is None:
        return {"assistance_mode": AssistanceMode.NORMAL}
    mode = await resolver.resolve_assistance_mode(
        subject_id=runtime.context.subject_id,
        inbound_message=state["message"],
    )
    return {"assistance_mode": mode}


def fan_out(state: TurnState) -> list[Send] | str:
    """Send one worker per task-to-execute (dominance order); skip to join when none."""
    worker_tasks = state.get("worker_tasks", ())
    if not worker_tasks:
        return "worker_join"
    assistance_mode = state.get("assistance_mode") or AssistanceMode.NORMAL
    return [
        Send(task.target.value, _WorkerInput(task=task, assistance_mode=assistance_mode))
        for task in worker_tasks
    ]


def _make_worker(target: ActiveSpecialist) -> Any:
    async def _worker(payload: _WorkerInput, runtime: Runtime[Context]) -> dict[str, Any]:
        ctx = runtime.context
        recorder = trace_recorder_or_noop(ctx.trace_recorder)
        task = payload["task"]
        assistance_mode = payload["assistance_mode"]
        specialist = ctx.specialists.get(target)
        if specialist is None:
            return {
                "executions": (
                    SpecialistExecution(
                        task=task, reply=specialist_unavailable_reply(), registered=False
                    ),
                )
            }
        reply = await observe_async(
            recorder,
            kind=TraceEventKind.SPECIALIST,
            name=f"specialist.{target.value}",
            subject_id=ctx.subject_id,
            attributes={"target": target.value, "assistance_mode": assistance_mode.value},
            operation=lambda: specialist.handle(
                subject_id=ctx.subject_id, message=task.message, assistance_mode=assistance_mode
            ),
            outcome_from_result=_specialist_trace_outcome,
        )
        return {"executions": (SpecialistExecution(task=task, reply=reply, registered=True),)}

    return _worker


async def worker_join(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Assemble fragments from executions; handle the post-reroute all-handoff fallback."""
    routing = state.get("routing")
    if isinstance(routing, AgentRoutingBoundary):
        return {}  # boundary fragment already set by a1_router
    executions = state.get("executions", ())
    if (
        state.get("rerouted", False)
        and executions
        and all(item.reply.handoff_required for item in executions)
    ):
        return {
            "fragments": (specialist_unavailable_reply(),),
            "executions": _EXECUTIONS_RESET,
            "proposed_specialist": None,
        }
    return {"fragments": tuple(item.reply for item in executions)}


def reroute_route(state: TurnState) -> str:
    """One-time direct-shortcut reroute when the active specialist handed off."""
    routing = state.get("routing")
    executions = state.get("executions", ())
    if (
        not state.get("rerouted", False)
        and isinstance(routing, AgentRoutingDirect)
        and executions
        and executions[0].reply.handoff_required
    ):
        return "reroute"
    return "crisis_escalation"


async def reroute(state: TurnState, runtime: Runtime[Context]) -> Command[str]:
    """Clear the direct-shortcut result and re-enter full A1 routing exactly once."""
    return Command(
        update={
            "rerouted": True,
            "executions": _EXECUTIONS_RESET,
            "fragments": (),
            "sub_tasks": (),
            "worker_tasks": (),
            "proposed_specialist": None,
        },
        goto="a1_router",
    )


async def crisis_escalation(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Escalate and publish crisis support at crisis levels; no-op otherwise."""
    ctx = runtime.context
    crisis_level = state.get("crisis_level", CrisisLevel.NONE)
    if crisis_level not in CRISIS_ESCALATION_LEVELS:
        return {}
    if ctx.crisis_escalation is None:
        result: CrisisEscalationResult = CrisisEscalationUnavailable()
    else:
        package = CrisisPackage(
            subject_id=ctx.subject_id,
            user_id=ctx.user_id,
            crisis_level=crisis_level,
            origin_visibility=ctx.origin_visibility,
            occurred_at=datetime.now(UTC),
            trigger_message=state["message"],
            bot_response=CRISIS_SUPPORT_BODY,
            session_transcript=state["message"],
        )
        result = await ctx.crisis_escalation.escalate(package)
    await ctx.outbound_dispatcher.dispatch(
        OutboundDispatchRequest(
            body=CRISIS_SUPPORT_BODY,
            assistance_mode=AssistanceMode.NORMAL,
            publish_target=ctx.publish_target,
            subject_id=ctx.subject_id,
            user_id=ctx.user_id,
        )
    )
    return {"crisis_escalation_result": result}


async def publish(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Guarded exit: each candidate fragment through OutputPolicy then OutboundDispatcher."""
    ctx = runtime.context
    crisis_level = state.get("crisis_level", CrisisLevel.NONE)
    results: list[PublishFragmentResult] = []
    for fragment in state.get("fragments", ()):
        results.append(
            await publish_fragment(
                fragment=fragment,
                inbound_message=state["message"],
                subject_id=ctx.subject_id,
                user_id=ctx.user_id,
                content_origin_visibility=ctx.content_origin_visibility,
                publish_target=ctx.publish_target,
                crisis_level=crisis_level,
                output_policy=ctx.output_policy,
                outbound_dispatcher=ctx.outbound_dispatcher,
                trace_recorder=ctx.trace_recorder,
            )
        )
    return {"publish_results": tuple(results)}


async def update_session_state(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Resolve active_specialist + topic and persist STM (MemoryStore authority)."""
    ctx = runtime.context
    stm = state.get("stm")
    executions = state.get("executions", ())
    current = None if state.get("rerouted", False) else (stm.active_specialist if stm else None)
    updated_specialist = _resolve_active_specialist(
        proposed_specialist=state.get("proposed_specialist"),
        current=current,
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
    await ctx.memory_store.save_stm(
        user_id=ctx.user_id,
        subject_id=ctx.subject_id,
        snapshot=StmSnapshot(
            subject_id=ctx.subject_id,
            active_intent=proposed_topic or (stm.active_intent if stm else None),
            last_turn_at=datetime.now(UTC),
            confidence=stm.confidence if stm else None,
            active_specialist=updated_specialist,
        ),
    )
    return {"active_specialist": updated_specialist}


# --- trace outcome helpers --------------------------------------------------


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


# --- graph builder ----------------------------------------------------------


def build_turn_graph(
    checkpointer: BaseCheckpointSaver[Any],
) -> CompiledStateGraph[TurnState, Context, TurnState, TurnState]:
    """Compile the student turn_graph with the given checkpointer."""
    graph: StateGraph[TurnState, Context, TurnState, TurnState] = StateGraph(
        TurnState, context_schema=Context
    )
    graph.add_node("begin_turn", begin_turn)
    graph.add_node("safety_node", safety_node)
    graph.add_node("a1_router", a1_router)
    graph.add_node("gate", _gate_passthrough)
    graph.add_node("assistance", assistance)
    graph.add_node(ActiveSpecialist.TUTOR.value, _make_worker(ActiveSpecialist.TUTOR))
    graph.add_node(ActiveSpecialist.ADMIN.value, _make_worker(ActiveSpecialist.ADMIN))
    graph.add_node(ActiveSpecialist.FEEDBACK.value, _make_worker(ActiveSpecialist.FEEDBACK))
    graph.add_node("worker_join", worker_join)
    graph.add_node("reroute", reroute)
    graph.add_node("crisis_escalation", crisis_escalation)
    graph.add_node("publish", publish)
    graph.add_node("update_session_state", update_session_state)

    graph.add_edge(START, "begin_turn")
    graph.add_edge("begin_turn", "safety_node")
    graph.add_edge("begin_turn", "a1_router")
    graph.add_edge("safety_node", "gate")
    graph.add_edge("a1_router", "gate")
    graph.add_conditional_edges("gate", gate_route, ["assistance", END])
    graph.add_conditional_edges(
        "assistance",
        fan_out,
        [
            ActiveSpecialist.TUTOR.value,
            ActiveSpecialist.ADMIN.value,
            ActiveSpecialist.FEEDBACK.value,
            "worker_join",
        ],
    )
    graph.add_edge(ActiveSpecialist.TUTOR.value, "worker_join")
    graph.add_edge(ActiveSpecialist.ADMIN.value, "worker_join")
    graph.add_edge(ActiveSpecialist.FEEDBACK.value, "worker_join")
    graph.add_conditional_edges("worker_join", reroute_route, ["reroute", "crisis_escalation"])
    graph.add_edge("crisis_escalation", "publish")
    graph.add_edge("publish", "update_session_state")
    graph.add_edge("update_session_state", END)
    return graph.compile(checkpointer=checkpointer)


async def _gate_passthrough(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    return {}


_CHECKPOINTER: BaseCheckpointSaver[Any] = InMemorySaver()
TURN_GRAPH: CompiledStateGraph[TurnState, Context, TurnState, TurnState] = build_turn_graph(
    _CHECKPOINTER
)


async def run_turn(initial: TurnState, context: Context) -> TurnState:
    """Invoke the compiled turn_graph on a fresh thread; delete it afterwards.

    STM authority is `MemoryStore` for this slice, so no cross-turn checkpoint
    continuity is needed — a unique per-invoke `thread_id` keeps invocations
    isolated (and tests hermetic), and the thread is deleted so the in-memory
    saver does not accumulate.
    """
    thread_id = uuid4().hex
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    try:
        result = await TURN_GRAPH.ainvoke(initial, config=config, context=context)
    finally:
        with contextlib.suppress(Exception):
            await _CHECKPOINTER.adelete_thread(thread_id)
    return cast(TurnState, result)
