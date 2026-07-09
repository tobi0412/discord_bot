"""Observability port for agent and infrastructure trace events."""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from enum import StrEnum
from typing import NewType, Protocol
from uuid import uuid4

from discord_bot.domain.models import SubjectId, UserId

TraceId = NewType("TraceId", str)
SpanId = NewType("SpanId", str)

TraceAttributeValue = str | int | bool | None
TraceAttributes = dict[str, TraceAttributeValue]


class TraceEventPhase(StrEnum):
    STARTED = "started"
    FINISHED = "finished"


class TraceEventKind(StrEnum):
    STUDENT_TURN = "student_turn"
    SAFETY = "safety"
    ROUTING = "routing"
    SPECIALIST = "specialist"
    OUTPUT_POLICY = "output_policy"
    OUTBOUND_DISPATCH = "outbound_dispatch"
    LLM = "llm"


class TraceOutcome(StrEnum):
    OK = "ok"
    SKIPPED = "skipped"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class TraceContext:
    """Current trace/span identifiers for nested instrumentation."""

    trace_id: TraceId
    span_id: SpanId


@dataclass(frozen=True, slots=True)
class TraceEvent:
    """One start or finish event for an observable run span."""

    trace_id: TraceId
    span_id: SpanId
    parent_span_id: SpanId | None
    kind: TraceEventKind
    name: str
    phase: TraceEventPhase
    subject_id: SubjectId | None = None
    user_id: UserId | None = None
    outcome: TraceOutcome | None = None
    latency_ms: int | None = None
    attributes: TraceAttributes = field(default_factory=dict)


class TraceRecorder(Protocol):
    """Record agent execution trace events for operations."""

    def record(self, event: TraceEvent) -> None:
        """Persist or emit one trace event."""


class NoopTraceRecorder:
    """Trace recorder used when observability is disabled."""

    def record(self, event: TraceEvent) -> None:
        del event


_CURRENT_TRACE_CONTEXT: ContextVar[TraceContext | None] = ContextVar(
    "discord_bot_trace_context",
    default=None,
)


def current_trace_context() -> TraceContext | None:
    """Return the active trace context for nested adapters."""
    return _CURRENT_TRACE_CONTEXT.get()


def set_current_trace_context(context: TraceContext | None) -> Token[TraceContext | None]:
    """Set the active trace context and return a reset token."""
    return _CURRENT_TRACE_CONTEXT.set(context)


def reset_current_trace_context(token: Token[TraceContext | None]) -> None:
    """Reset the active trace context from a token returned by set."""
    _CURRENT_TRACE_CONTEXT.reset(token)


def new_trace_id() -> TraceId:
    """Create an opaque trace identifier."""
    return TraceId(uuid4().hex)


def new_span_id() -> SpanId:
    """Create an opaque span identifier."""
    return SpanId(uuid4().hex[:16])
