"""Application helpers for safe trace span recording."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager

from discord_bot.domain.models import SubjectId, UserId
from discord_bot.domain.ports.observability import (
    NoopTraceRecorder,
    SpanId,
    TraceAttributes,
    TraceContext,
    TraceEvent,
    TraceEventKind,
    TraceEventPhase,
    TraceOutcome,
    TraceRecorder,
    current_trace_context,
    new_span_id,
    new_trace_id,
    reset_current_trace_context,
    set_current_trace_context,
)


def trace_recorder_or_noop(trace_recorder: TraceRecorder | None) -> TraceRecorder:
    """Return a usable recorder even when observability is disabled."""
    return trace_recorder if trace_recorder is not None else NoopTraceRecorder()


async def observe_async[T](
    trace_recorder: TraceRecorder,
    *,
    kind: TraceEventKind,
    name: str,
    operation: Callable[[], Awaitable[T]],
    subject_id: SubjectId | None = None,
    user_id: UserId | None = None,
    attributes: TraceAttributes | None = None,
    outcome_from_result: Callable[[T], TraceOutcome] | None = None,
) -> T:
    """Run one async operation inside a trace span."""
    with trace_span(
        trace_recorder,
        kind=kind,
        name=name,
        subject_id=subject_id,
        user_id=user_id,
        attributes=attributes,
    ) as span:
        try:
            result = await operation()
        except Exception:
            span.finish(TraceOutcome.FAILED)
            raise
        span.finish(
            outcome_from_result(result) if outcome_from_result is not None else TraceOutcome.OK
        )
        return result


@contextmanager
def trace_span(
    trace_recorder: TraceRecorder,
    *,
    kind: TraceEventKind,
    name: str,
    subject_id: SubjectId | None = None,
    user_id: UserId | None = None,
    attributes: TraceAttributes | None = None,
) -> Iterator[_OpenTraceSpan]:
    """Create a nested trace span and keep current context for child adapters."""
    parent = current_trace_context()
    trace_id = parent.trace_id if parent is not None else new_trace_id()
    span_id = new_span_id()
    context = TraceContext(trace_id=trace_id, span_id=span_id)
    start = time.perf_counter()
    _safe_record(
        trace_recorder,
        TraceEvent(
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=parent.span_id if parent is not None else None,
            kind=kind,
            name=name,
            phase=TraceEventPhase.STARTED,
            subject_id=subject_id,
            user_id=user_id,
            attributes=attributes or {},
        ),
    )
    token = set_current_trace_context(context)
    span = _OpenTraceSpan(
        trace_recorder=trace_recorder,
        context=context,
        parent_span_id=parent.span_id if parent is not None else None,
        kind=kind,
        name=name,
        subject_id=subject_id,
        user_id=user_id,
        attributes=attributes or {},
        start=start,
    )
    try:
        yield span
    finally:
        reset_current_trace_context(token)


class _OpenTraceSpan:
    def __init__(
        self,
        *,
        trace_recorder: TraceRecorder,
        context: TraceContext,
        parent_span_id: SpanId | None,
        kind: TraceEventKind,
        name: str,
        subject_id: SubjectId | None,
        user_id: UserId | None,
        attributes: TraceAttributes,
        start: float,
    ) -> None:
        self._trace_recorder = trace_recorder
        self._context = context
        self._parent_span_id = parent_span_id
        self._kind = kind
        self._name = name
        self._subject_id = subject_id
        self._user_id = user_id
        self._attributes = attributes
        self._start = start
        self._finished = False

    def finish(
        self,
        outcome: TraceOutcome,
        *,
        attributes: TraceAttributes | None = None,
    ) -> None:
        if self._finished:
            return
        self._finished = True
        merged = dict(self._attributes)
        if attributes:
            merged.update(attributes)
        _safe_record(
            self._trace_recorder,
            TraceEvent(
                trace_id=self._context.trace_id,
                span_id=self._context.span_id,
                parent_span_id=self._parent_span_id,
                kind=self._kind,
                name=self._name,
                phase=TraceEventPhase.FINISHED,
                subject_id=self._subject_id,
                user_id=self._user_id,
                outcome=outcome,
                latency_ms=int((time.perf_counter() - self._start) * 1000),
                attributes=merged,
            ),
        )


def _safe_record(trace_recorder: TraceRecorder, event: TraceEvent) -> None:
    try:
        trace_recorder.record(event)
    except Exception:
        return
