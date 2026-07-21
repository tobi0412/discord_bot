"""Compiled LangGraph StateGraph for the student turn (ADR-0004 §1).

Behavior-preserving relocation of the former `student_turn` pipeline. A1, A3,
and A5 use native tool-calling (#126); A2 migrates separately in #127. Isolation
keys + injected ports ride `Runtime[Context]` (never checkpointed, never
model-supplied); `TurnState` carries per-turn scratch plus the durable `stm`
snapshot channel — STM authority is the checkpointer (#128), and all Store/pointer
I/O lives in the `graph/memory` session wrapper, not these nodes.
"""

from __future__ import annotations

import contextlib
import functools
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Overwrite, Send

from discord_bot.domain.crisis import (
    CRISIS_ESCALATION_LEVELS,
    CRISIS_SUPPORT_BODY,
    CrisisEscalationResult,
    CrisisPackage,
    GatewayFailed,
    GatewayUnavailable,
)
from discord_bot.domain.fail_closed_reply import (
    CONFIG_SETUP_REQUIRED_BODY,
    HARD_FAIL_CLOSED_BODY,
)
from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    OriginVisibility,
    ParticipantRole,
    SubjectId,
    TerminalKind,
    UserId,
)
from discord_bot.domain.ports.assistance_mode_resolver import AssistanceModeResolver
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatcher,
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchResult,
    OutboundDispatchUnavailable,
    PublishTarget,
)
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.specialist_reply import specialist_unavailable_reply
from discord_bot.domain.turn import (
    ActiveSpecialist,
    ChannelMetadata,
    InputExtractionRejected,
    SpecialistReply,
    SpecialistSubTask,
    StmSnapshot,
    ValidatedCode,
)
from discord_bot.graph.agents.a1_coordinator import A1Coordinator
from discord_bot.graph.agents.specialist import SpecialistRegistry
from discord_bot.graph.langsmith_observability import (
    ObservabilityOutcome,
    ObservabilityRoutingKind,
    attach_run_metadata,
    worst_observability_outcome,
)
from discord_bot.graph.publishing.publish_fragment import (
    PublishFragmentDelivered,
    PublishFragmentPolicyUnavailable,
    PublishFragmentResult,
    publish_fragment,
)

# --- routing taxonomy (absorbed from the deleted agent_routing.py) ----------


@dataclass(frozen=True, slots=True)
class AgentRoutingDecomposition:
    """A1 produced parallel specialist sub-tasks."""

    sub_tasks: tuple[SpecialistSubTask, ...]
    proposed_active_specialist: ActiveSpecialist

    def reported_sub_tasks(self) -> tuple[SpecialistSubTask, ...]:
        return self.sub_tasks

    def worker_tasks(self) -> tuple[SpecialistSubTask, ...]:
        return self.sub_tasks

    def proposed_specialist(self) -> ActiveSpecialist | None:
        return self.proposed_active_specialist

    def preset_fragments(self) -> tuple[SpecialistReply, ...] | None:
        return None

    def should_reroute_on_handoff(
        self, *, already_rerouted: bool, executions: Sequence[SpecialistExecution]
    ) -> bool:
        return False

    def routing_outcome(self) -> ObservabilityOutcome:
        return ObservabilityOutcome.OK

    def routing_kind(self) -> ObservabilityRoutingKind:
        return ObservabilityRoutingKind.DECOMPOSITION

    def specialist_target_ids(self) -> str:
        return ",".join(task.target.value for task in self.sub_tasks)


@dataclass(frozen=True, slots=True)
class AgentRoutingBoundary:
    """A1 could not route to a specialist."""

    reply: SpecialistReply

    def reported_sub_tasks(self) -> tuple[SpecialistSubTask, ...]:
        return ()

    def worker_tasks(self) -> tuple[SpecialistSubTask, ...]:
        return ()

    def proposed_specialist(self) -> ActiveSpecialist | None:
        return None

    def preset_fragments(self) -> tuple[SpecialistReply, ...] | None:
        return (self.reply,)

    def should_reroute_on_handoff(
        self, *, already_rerouted: bool, executions: Sequence[SpecialistExecution]
    ) -> bool:
        return False

    def routing_outcome(self) -> ObservabilityOutcome:
        return ObservabilityOutcome.SKIPPED

    def routing_kind(self) -> ObservabilityRoutingKind:
        return ObservabilityRoutingKind.BOUNDARY

    def specialist_target_ids(self) -> str:
        return ""


@dataclass(frozen=True, slots=True)
class AgentRoutingDirect:
    """Continuing conversation routed directly to active_specialist."""

    specialist: ActiveSpecialist
    task: SpecialistSubTask

    def reported_sub_tasks(self) -> tuple[SpecialistSubTask, ...]:
        return ()

    def worker_tasks(self) -> tuple[SpecialistSubTask, ...]:
        return (self.task,)

    def proposed_specialist(self) -> ActiveSpecialist | None:
        return self.specialist

    def preset_fragments(self) -> tuple[SpecialistReply, ...] | None:
        return None

    def should_reroute_on_handoff(
        self, *, already_rerouted: bool, executions: Sequence[SpecialistExecution]
    ) -> bool:
        return not already_rerouted and bool(executions) and executions[0].reply.handoff_required

    def routing_outcome(self) -> ObservabilityOutcome:
        return ObservabilityOutcome.OK

    def routing_kind(self) -> ObservabilityRoutingKind:
        return ObservabilityRoutingKind.STICKY

    def specialist_target_ids(self) -> str:
        return self.specialist.value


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
    boundary = a1_result.boundary_reply()
    if boundary is not None:
        return AgentRoutingBoundary(reply=boundary)
    decomposition = a1_result.decomposition()
    assert decomposition is not None
    sub_tasks, proposed = decomposition
    return AgentRoutingDecomposition(
        sub_tasks=sub_tasks,
        proposed_active_specialist=proposed,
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
    output_policy: OutputPolicy
    outbound_dispatcher: OutboundDispatcher
    specialists: SpecialistRegistry
    turn_started_at: datetime
    crisis_escalation: CrisisEscalation | None = None
    assistance_mode_resolver: AssistanceModeResolver | None = None
    input_rejection: InputExtractionRejected | None = None
    reply_to_message_id: str | None = None


# --- state ------------------------------------------------------------------


def _merge_executions(
    current: tuple[SpecialistExecution, ...],
    update: tuple[SpecialistExecution, ...],
) -> tuple[SpecialistExecution, ...]:
    """Append fan-out executions. Clears use ``Overwrite(value=())`` at write sites."""
    return (*current, *update)


def _merge_terminal_kind(
    current: TerminalKind | None, update: TerminalKind | None
) -> TerminalKind | None:
    """Reducer so the concurrent safety ∥ routing superstep can set ``terminal_kind``
    from both branches at once (safety unavailable + an a1_router crash) without a
    ``LastValue`` conflict. Order-insensitive: an unforeseen crash is the more actionable
    signal, so it wins; otherwise keep whichever cause is set."""
    if TerminalKind.UNFORESEEN_CRASH in (current, update):
        return TerminalKind.UNFORESEEN_CRASH
    return update if update is not None else current


class TurnState(TypedDict, total=False):
    """Per-turn scratch + durable STM snapshot; checkpointed."""

    # per-turn scratch (reset by begin_turn)
    message: str
    seed_stm: StmSnapshot | None
    routing_stm: StmSnapshot | None
    terminal_kind: Annotated[TerminalKind | None, _merge_terminal_kind]
    crisis_level: CrisisLevel
    routing: AgentRoutingResult | None
    sub_tasks: tuple[SpecialistSubTask, ...]
    assistance_mode: AssistanceMode | None
    executions: Annotated[tuple[SpecialistExecution, ...], _merge_executions]
    fragments: tuple[SpecialistReply, ...]
    rerouted: bool
    crisis_escalation_result: CrisisEscalationResult | None
    publish_results: tuple[PublishFragmentResult, ...]
    active_specialist: ActiveSpecialist | None
    fail_closed_notified: bool
    # durable STM (exempt from the begin_turn scrub)
    stm: StmSnapshot | None


class _WorkerInput(TypedDict):
    """Payload delivered to a worker node via `Send`."""

    task: SpecialistSubTask
    assistance_mode: AssistanceMode


# --- nodes ------------------------------------------------------------------


async def begin_turn(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Seed STM from the checkpoint (session reuse) or wrapper (new session); scrub scratch.

    STM is the durable ``stm`` checkpoint channel: on session reuse it survives from
    the prior turn; on a new session the wrapper supplies ``seed_stm`` (LTM continuity
    topic). All Store/checkpointer I/O lives in the session wrapper, not this node.
    """
    checkpoint_stm = state.get("stm")
    seed_stm = state.get("seed_stm")
    routing_stm = seed_stm or checkpoint_stm
    if routing_stm is None:
        routing_stm = StmSnapshot(
            subject_id=runtime.context.subject_id,
            active_intent=None,
            last_turn_at=None,
            confidence=None,
            active_specialist=None,
            origin_visibility=runtime.context.origin_visibility,
            active_intent_origin_visibility=None,
        )
    durable_stm = checkpoint_stm or routing_stm
    return {
        "stm": durable_stm,
        "routing_stm": routing_stm,
        "terminal_kind": None,
        "crisis_level": CrisisLevel.NONE,
        "routing": None,
        "sub_tasks": (),
        "assistance_mode": None,
        "executions": Overwrite(value=()),
        "fragments": (),
        "rerouted": False,
        "crisis_escalation_result": None,
        "publish_results": (),
        "active_specialist": None,
        "fail_closed_notified": False,
    }


async def safety_node(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Classify safety in parallel with routing."""
    ctx = runtime.context
    result = await ctx.safety_classifier.classify(message=state["message"])
    crisis_level = result.assigned_crisis_level()
    if crisis_level is None:
        attach_run_metadata(
            crisis_level=CrisisLevel.NONE,
            outcome=ObservabilityOutcome.UNAVAILABLE,
        )
        return {
            "terminal_kind": TerminalKind.SAFETY_UNAVAILABLE,
            "crisis_level": CrisisLevel.NONE,
        }
    attach_run_metadata(
        crisis_level=crisis_level,
        outcome=ObservabilityOutcome.OK,
    )
    return {"crisis_level": crisis_level}


async def a1_router(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Route to A1 or the active specialist (first pass); full A1 on the reroute pass."""
    ctx = runtime.context
    message = state["message"]
    rerouted = state.get("rerouted", False)

    async def _op() -> AgentRoutingResult:
        if ctx.input_rejection is not None:
            return AgentRoutingBoundary(
                reply=SpecialistReply(
                    body=ctx.input_rejection.body,
                    handoff_required=False,
                )
            )
        if rerouted:
            return await route_via_a1(message=message, a1=ctx.a1)
        return await _route_first_pass(
            stm=state.get("routing_stm"),
            message=message,
            a1=ctx.a1,
        )

    routing = await _op()
    attach_run_metadata(
        agent_id="a1",
        routing_kind=(
            ObservabilityRoutingKind.HANDOFF_REROUTE
            if rerouted and isinstance(routing, AgentRoutingDecomposition)
            else routing.routing_kind()
        ),
        specialist_targets=routing.specialist_target_ids(),
        outcome=routing.routing_outcome(),
    )
    updates: dict[str, Any] = {
        "routing": routing,
        "sub_tasks": routing.reported_sub_tasks(),
    }
    preset = routing.preset_fragments()
    if preset is not None:
        updates["fragments"] = preset
    return updates


def gate_route(state: TurnState) -> str:
    """Join safety ∥ routing; hard-stop into the single terminal on any hard failure."""
    return "assistance" if state.get("terminal_kind") is None else "fail_closed"


async def assistance(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Resolve assistance_mode once (idempotent across the reroute loop)."""
    if state.get("assistance_mode") is not None:
        attach_run_metadata(
            assistance_mode=state["assistance_mode"],
            outcome=ObservabilityOutcome.SKIPPED,
        )
        return {}
    resolver = runtime.context.assistance_mode_resolver
    if resolver is None:
        attach_run_metadata(
            assistance_mode=AssistanceMode.NORMAL,
            outcome=ObservabilityOutcome.OK,
        )
        return {"assistance_mode": AssistanceMode.NORMAL}
    mode = await resolver.resolve_assistance_mode(
        subject_id=runtime.context.subject_id,
        inbound_message=state["message"],
    )
    attach_run_metadata(assistance_mode=mode, outcome=ObservabilityOutcome.OK)
    return {"assistance_mode": mode}


def fan_out(state: TurnState) -> list[Send] | str:
    """Send one worker per task-to-execute (dominance order); skip to join when none."""
    routing = state.get("routing")
    worker_tasks = () if routing is None else routing.worker_tasks()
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
        task = payload["task"]
        assistance_mode = payload["assistance_mode"]
        specialist = ctx.specialists.get(target)
        if specialist is None:
            attach_run_metadata(
                agent_id=target.value,
                assistance_mode=assistance_mode,
                outcome=ObservabilityOutcome.UNAVAILABLE,
            )
            return {
                "executions": (
                    SpecialistExecution(
                        task=task, reply=specialist_unavailable_reply(), registered=False
                    ),
                )
            }
        reply = await specialist.handle(
            subject_id=ctx.subject_id,
            message=task.message,
            assistance_mode=assistance_mode,
            validated_code=ctx.validated_code if target is ActiveSpecialist.TUTOR else None,
        )
        attach_run_metadata(
            agent_id=target.value,
            assistance_mode=assistance_mode,
            outcome=(
                ObservabilityOutcome.SKIPPED
                if reply.handoff_required and not reply.body.strip()
                else ObservabilityOutcome.OK
            ),
        )
        return {"executions": (SpecialistExecution(task=task, reply=reply, registered=True),)}

    return _worker


async def worker_join(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Assemble fragments from executions; handle empty all-handoff fallback.

    Parallel decomposition and the post-reroute pass must not go silent when every
    specialist returns an empty handoff (A1 already split the turn; there is no
    further reroute). Direct sticky handoffs still pass through so ``reroute_route``
    can re-enter A1 once.

    No ``terminal_kind`` check here: on a worker hard fail-closed the assembled fragments
    are simply never consumed, because ``reroute_route`` diverts to ``fail_closed`` before
    ``publish`` runs.
    """
    routing = state.get("routing")
    if routing is not None and routing.preset_fragments() is not None:
        return {}  # boundary fragment already set by a1_router
    executions = state.get("executions", ())
    if _all_empty_handoffs(executions) and _should_fallback_empty_handoffs(
        routing=routing, rerouted=state.get("rerouted", False)
    ):
        return {
            "fragments": (specialist_unavailable_reply(),),
            "executions": Overwrite(value=()),
        }
    return {"fragments": tuple(item.reply for item in executions)}


def _all_empty_handoffs(executions: Sequence[SpecialistExecution]) -> bool:
    return bool(executions) and all(
        item.reply.handoff_required and not item.reply.body.strip() for item in executions
    )


def _should_fallback_empty_handoffs(*, routing: AgentRoutingResult | None, rerouted: bool) -> bool:
    if rerouted:
        return True
    return isinstance(routing, AgentRoutingDecomposition)


def reroute_route(state: TurnState) -> str:
    """One-time direct-shortcut reroute when the active specialist handed off;
    hard-stop into the terminal when a worker fail-closed."""
    if state.get("terminal_kind") is not None:
        return "fail_closed"
    routing = state.get("routing")
    executions = state.get("executions", ())
    if routing is not None and routing.should_reroute_on_handoff(
        already_rerouted=state.get("rerouted", False),
        executions=executions,
    ):
        return "reroute"
    return "crisis_escalation"


async def reroute(state: TurnState, runtime: Runtime[Context]) -> Command[str]:
    """Clear the direct-shortcut result and re-enter full A1 routing exactly once."""
    return Command(
        update={
            "rerouted": True,
            "executions": Overwrite(value=()),
            "fragments": (),
            "sub_tasks": (),
        },
        goto="a1_router",
    )


async def crisis_escalation(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Escalate and publish crisis support at crisis levels; no-op otherwise."""
    ctx = runtime.context
    crisis_level = state.get("crisis_level", CrisisLevel.NONE)
    if crisis_level not in CRISIS_ESCALATION_LEVELS:
        attach_run_metadata(
            crisis_level=crisis_level,
            outcome=ObservabilityOutcome.SKIPPED,
        )
        return {}
    if ctx.crisis_escalation is None:
        result: CrisisEscalationResult = GatewayUnavailable()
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
    dispatch_result = await ctx.outbound_dispatcher.dispatch(
        OutboundDispatchRequest(
            body=CRISIS_SUPPORT_BODY,
            assistance_mode=AssistanceMode.NORMAL,
            publish_target=ctx.publish_target,
            subject_id=ctx.subject_id,
            user_id=ctx.user_id,
        )
    )
    attach_run_metadata(
        crisis_level=crisis_level,
        outcome=_crisis_observability_outcome(result, dispatch_result),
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
                reply_to_message_id=ctx.reply_to_message_id,
            )
        )
    if _should_dispatch_config_setup_notice(ctx=ctx, state=state, results=results):
        with contextlib.suppress(Exception):
            await ctx.outbound_dispatcher.dispatch(
                OutboundDispatchRequest(
                    body=CONFIG_SETUP_REQUIRED_BODY,
                    assistance_mode=AssistanceMode.NORMAL,
                    publish_target=ctx.publish_target,
                    subject_id=ctx.subject_id,
                    user_id=ctx.user_id,
                )
            )
    attach_run_metadata(
        assistance_mode=state.get("assistance_mode"),
        crisis_level=crisis_level,
        outcome=_publish_observability_outcome(results),
    )
    return {"publish_results": tuple(results)}


def _should_dispatch_config_setup_notice(
    *,
    ctx: Context,
    state: TurnState,
    results: list[PublishFragmentResult],
) -> bool:
    """Publish a minimal non-substantive line when Config blocks specialist output."""
    if ctx.input_rejection is not None:
        return False
    fragments = state.get("fragments", ())
    if not any(fragment.body.strip() for fragment in fragments):
        return False
    if any(isinstance(result, PublishFragmentDelivered) for result in results):
        return False
    return any(isinstance(result, PublishFragmentPolicyUnavailable) for result in results)


async def update_session_state(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Resolve active_specialist + topic and write the durable STM checkpoint channel.

    STM authority is the checkpointer now: returning the ``stm`` channel persists it
    for the session thread (the wrapper mirrors ``last_turn_at``/``active_intent`` onto
    the pointer post-turn). Skipped entirely when safety is unavailable (hard-stop
    before this node = no STM save).
    """
    ctx = runtime.context
    stm = state.get("routing_stm") or state.get("stm")
    executions = state.get("executions", ())
    current = None if state.get("rerouted", False) else (stm.active_specialist if stm else None)
    routing = state.get("routing")
    updated_specialist = _resolve_active_specialist(
        proposed_specialist=None if routing is None else routing.proposed_specialist(),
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
    return {
        "active_specialist": updated_specialist,
        "stm": StmSnapshot(
            subject_id=ctx.subject_id,
            active_intent=proposed_topic or (stm.active_intent if stm else None),
            last_turn_at=ctx.turn_started_at,
            confidence=stm.confidence if stm else None,
            active_specialist=updated_specialist,
            origin_visibility=ctx.origin_visibility,
            active_intent_origin_visibility=(
                ctx.origin_visibility
                if proposed_topic is not None
                else (stm.active_intent_origin_visibility if stm else None)
            ),
        ),
    }


async def fail_closed(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    """Hard fail-closed terminal: fixed non-LLM try-again line, no STM (ADR-0004 §5).

    Every hard failure converges here: a safety-unavailable ``gate_route`` and the
    per-node ``_fail_closed_guard`` (an unforeseen crash) both route in. Publishes only
    ``HARD_FAIL_CLOSED_BODY`` via ``OutboundDispatcher`` (no specialist / policy path, no
    model call). Concurrent crash paths may enter this node more than once in one turn
    (guard ``goto`` plus a sibling-driven ``gate_route`` / ``reroute_route``); the
    try-again line publishes at most once. The wrapper sees ``terminal_kind`` set and
    saves no STM (dropping a just-minted thread). Dispatch is best-effort: a broken
    dispatcher must not escape the terminal. Records a ``FAILED`` observability outcome
    so a swallowed crash stays visible in LangSmith (the raise never surfaces as an
    errored run); ``attach_run_metadata`` never affects turn behavior on failure.
    """
    if state.get("fail_closed_notified"):
        attach_run_metadata(outcome=ObservabilityOutcome.FAILED)
        return {}
    ctx = runtime.context
    with contextlib.suppress(Exception):
        await ctx.outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=HARD_FAIL_CLOSED_BODY,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=ctx.publish_target,
                subject_id=ctx.subject_id,
                user_id=ctx.user_id,
            )
        )
    attach_run_metadata(outcome=ObservabilityOutcome.FAILED)
    return {"fail_closed_notified": True}


_TurnNode = Callable[..., Awaitable[Any]]


def _fail_closed_guard(node: _TurnNode) -> _TurnNode:
    """Wrap a turn-graph node so an unforeseen raise becomes a hard fail-closed,
    routed into the single ``fail_closed`` terminal instead of escaping ``ainvoke``.

    Applied uniformly to every node except the terminal itself (a node must never route
    its own failure back to itself). Catching **in-band** — the node returns a ``Command``
    rather than raising — is what lets one mechanism cover both sequentially and
    concurrently scheduled nodes: LangGraph's background executor re-raises a concurrent
    task's exception before any post-hoc ``error_handler`` could act, but it never sees an
    exception from a node that caught its own. On a concurrent-node crash the ``goto``
    bypasses that node's join, and the sibling still drives the terminal-aware
    ``gate_route`` / ``reroute_route`` to ``fail_closed``. Control-flow signals
    (``GraphBubbleUp``, e.g. ``interrupt()``) are re-raised untouched.
    """

    @functools.wraps(node)
    async def _guarded(*args: Any, **kwargs: Any) -> Any:
        try:
            return await node(*args, **kwargs)
        except GraphBubbleUp:
            raise
        except Exception:
            return Command(
                update={"terminal_kind": TerminalKind.UNFORESEEN_CRASH}, goto="fail_closed"
            )

    return _guarded


def _crisis_observability_outcome(
    escalation_result: CrisisEscalationResult,
    dispatch_result: OutboundDispatchResult,
) -> ObservabilityOutcome:
    return worst_observability_outcome(
        (
            _CRISIS_ESCALATION_OUTCOMES.get(type(escalation_result), ObservabilityOutcome.OK),
            _OUTBOUND_DISPATCH_OUTCOMES.get(type(dispatch_result), ObservabilityOutcome.OK),
        )
    )


_CRISIS_ESCALATION_OUTCOMES: dict[type[object], ObservabilityOutcome] = {
    GatewayFailed: ObservabilityOutcome.FAILED,
    GatewayUnavailable: ObservabilityOutcome.UNAVAILABLE,
}

_OUTBOUND_DISPATCH_OUTCOMES: dict[type[object], ObservabilityOutcome] = {
    OutboundDispatchFailed: ObservabilityOutcome.FAILED,
    OutboundDispatchUnavailable: ObservabilityOutcome.UNAVAILABLE,
}


def _publish_observability_outcome(
    results: list[PublishFragmentResult],
) -> ObservabilityOutcome:
    return worst_observability_outcome(result.observability_outcome() for result in results)


# --- graph builder ----------------------------------------------------------


def build_turn_graph(
    checkpointer: BaseCheckpointSaver[Any],
) -> CompiledStateGraph[TurnState, Context, TurnState, TurnState]:
    """Compile the student turn_graph with the given checkpointer."""
    graph: StateGraph[TurnState, Context, TurnState, TurnState] = StateGraph(
        TurnState, context_schema=Context
    )

    def _node(name: str, fn: _TurnNode) -> None:
        # Every node is fail-closed guarded, uniformly — no sequential/concurrent
        # distinction. `fail_closed` itself is added raw below (a node must not route
        # its own failure back to itself).
        graph.add_node(name, _fail_closed_guard(fn))

    _node("begin_turn", begin_turn)
    _node("safety_node", safety_node)
    _node("a1_router", a1_router)
    _node("gate", _gate_passthrough)
    _node("assistance", assistance)
    _node(ActiveSpecialist.TUTOR.value, _make_worker(ActiveSpecialist.TUTOR))
    _node(ActiveSpecialist.ADMIN.value, _make_worker(ActiveSpecialist.ADMIN))
    _node(ActiveSpecialist.FEEDBACK.value, _make_worker(ActiveSpecialist.FEEDBACK))
    _node("worker_join", worker_join)
    _node("reroute", reroute)
    _node("crisis_escalation", crisis_escalation)
    _node("publish", publish)
    _node("update_session_state", update_session_state)
    graph.add_node("fail_closed", fail_closed)

    graph.add_edge(START, "begin_turn")
    graph.add_edge("begin_turn", "safety_node")
    graph.add_edge("begin_turn", "a1_router")
    graph.add_edge("safety_node", "gate")
    graph.add_edge("a1_router", "gate")
    graph.add_conditional_edges("gate", gate_route, ["assistance", "fail_closed"])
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
    graph.add_conditional_edges(
        "worker_join", reroute_route, ["reroute", "crisis_escalation", "fail_closed"]
    )
    graph.add_edge("crisis_escalation", "publish")
    graph.add_edge("publish", "update_session_state")
    graph.add_edge("update_session_state", END)
    graph.add_edge("fail_closed", END)
    return graph.compile(checkpointer=checkpointer)


async def _gate_passthrough(state: TurnState, runtime: Runtime[Context]) -> dict[str, Any]:
    return {}
