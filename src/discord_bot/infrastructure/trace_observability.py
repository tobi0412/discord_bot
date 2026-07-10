"""Trace observability implementations for runtime operations."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Lock

from discord_bot.domain.models import SubjectId, UserId
from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionResult,
    LlmCompletionSuccess,
)
from discord_bot.domain.ports.observability import (
    SpanId,
    TraceAttributes,
    TraceEvent,
    TraceEventKind,
    TraceEventPhase,
    TraceId,
    TraceOutcome,
    TraceRecorder,
    current_trace_context,
    new_span_id,
    new_trace_id,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class QueryableTraceSpan:
    """One merged span node reconstructed from started/finished events."""

    trace_id: TraceId
    span_id: SpanId
    parent_span_id: SpanId | None
    kind: TraceEventKind
    name: str
    subject_id: SubjectId | None
    user_id: UserId | None
    outcome: TraceOutcome | None
    latency_ms: int | None
    attributes: TraceAttributes
    children: tuple[QueryableTraceSpan, ...] = ()


class LoggingTraceRecorder(TraceRecorder):
    """Emit one structured log line for each trace event."""

    def record(self, event: TraceEvent) -> None:
        logger.info(
            (
                "agent_trace trace_id=%s span_id=%s parent_span_id=%s kind=%s "
                "name=%s phase=%s outcome=%s latency_ms=%s subject_id=%s user_id=%s "
                "attributes=%s"
            ),
            event.trace_id,
            event.span_id,
            event.parent_span_id,
            event.kind.value,
            event.name,
            event.phase.value,
            event.outcome.value if event.outcome is not None else None,
            event.latency_ms,
            event.subject_id,
            event.user_id,
            event.attributes,
        )


class JsonlTraceRecorder(TraceRecorder):
    """Append metadata-only trace events to a local JSONL file."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._lock = Lock()

    def record(self, event: TraceEvent) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(_event_to_record(event), ensure_ascii=False, sort_keys=True)
        with self._lock, self._path.open("a", encoding="utf-8") as handle:
            handle.write(f"{line}\n")


class JsonlTraceReader:
    """Read local JSONL traces and reconstruct inspectable span trees."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)

    def trace_ids(self) -> tuple[TraceId, ...]:
        seen: set[TraceId] = set()
        ordered: list[TraceId] = []
        for event in self.events():
            if event.trace_id in seen:
                continue
            seen.add(event.trace_id)
            ordered.append(event.trace_id)
        return tuple(ordered)

    def events(self, *, trace_id: TraceId | str | None = None) -> tuple[TraceEvent, ...]:
        if not self._path.exists():
            return ()
        wanted = TraceId(str(trace_id)) if trace_id is not None else None
        events: list[TraceEvent] = []
        with self._path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                event = _event_from_record(json.loads(line))
                if wanted is None or event.trace_id == wanted:
                    events.append(event)
        return tuple(events)

    def span_tree(self, trace_id: TraceId | str) -> tuple[QueryableTraceSpan, ...]:
        events = self.events(trace_id=trace_id)
        spans: dict[SpanId, QueryableTraceSpan] = {}
        first_seen: dict[SpanId, int] = {}
        for index, event in enumerate(events):
            first_seen.setdefault(event.span_id, index)
            existing = spans.get(event.span_id)
            updated = _span_from_event(event) if existing is None else _merge_span(existing, event)
            spans[event.span_id] = updated

        children_by_parent: dict[SpanId, list[QueryableTraceSpan]] = {}
        roots: list[QueryableTraceSpan] = []
        for span in sorted(spans.values(), key=lambda item: first_seen[item.span_id]):
            if span.parent_span_id is None:
                roots.append(span)
                continue
            children_by_parent.setdefault(span.parent_span_id, []).append(span)

        return tuple(_with_children(root, children_by_parent, first_seen) for root in roots)


class ObservedLLMClient(LLMClient):
    """LLM client decorator that records metadata-only completion spans."""

    def __init__(
        self,
        *,
        inner: LLMClient,
        trace_recorder: TraceRecorder,
        model_alias: str,
    ) -> None:
        self._inner = inner
        self._trace_recorder = trace_recorder
        self._model_alias = model_alias

    async def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        context = current_trace_context()
        trace_id = context.trace_id if context is not None else new_trace_id()
        parent_span_id = context.span_id if context is not None else None
        span_id = new_span_id()
        attributes = {
            "logical_caller": request.logical_caller,
            "model_alias": self._model_alias,
            "prompt_chars": len(request.prompt),
            "system_chars": len(request.system or ""),
            "captures_content": False,
        }
        self._safe_record(
            TraceEvent(
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=parent_span_id,
                kind=TraceEventKind.LLM,
                name=request.logical_caller or "llm.complete",
                phase=TraceEventPhase.STARTED,
                attributes=attributes,
            )
        )
        start = time.perf_counter()
        try:
            result = await self._inner.complete(request)
        except Exception:
            self._safe_record(
                TraceEvent(
                    trace_id=trace_id,
                    span_id=span_id,
                    parent_span_id=parent_span_id,
                    kind=TraceEventKind.LLM,
                    name=request.logical_caller or "llm.complete",
                    phase=TraceEventPhase.FINISHED,
                    outcome=TraceOutcome.FAILED,
                    latency_ms=int((time.perf_counter() - start) * 1000),
                    attributes=attributes,
                )
            )
            raise
        outcome = (
            TraceOutcome.OK
            if isinstance(result, LlmCompletionSuccess)
            else TraceOutcome.UNAVAILABLE
        )
        finish_attributes = dict(attributes)
        if isinstance(result, LlmCompletionSuccess):
            finish_attributes["completion_chars"] = len(result.content)
        self._safe_record(
            TraceEvent(
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=parent_span_id,
                kind=TraceEventKind.LLM,
                name=request.logical_caller or "llm.complete",
                phase=TraceEventPhase.FINISHED,
                outcome=outcome,
                latency_ms=int((time.perf_counter() - start) * 1000),
                attributes=finish_attributes,
            )
        )
        return result

    def _safe_record(self, event: TraceEvent) -> None:
        try:
            self._trace_recorder.record(event)
        except Exception:
            return


def _event_to_record(event: TraceEvent) -> dict[str, object]:
    return {
        "trace_id": str(event.trace_id),
        "span_id": str(event.span_id),
        "parent_span_id": str(event.parent_span_id) if event.parent_span_id is not None else None,
        "kind": event.kind.value,
        "name": event.name,
        "phase": event.phase.value,
        "subject_id": str(event.subject_id) if event.subject_id is not None else None,
        "user_id": str(event.user_id) if event.user_id is not None else None,
        "outcome": event.outcome.value if event.outcome is not None else None,
        "latency_ms": event.latency_ms,
        "attributes": event.attributes,
    }


def _event_from_record(record: dict[str, object]) -> TraceEvent:
    parent_span_id = record.get("parent_span_id")
    subject_id = record.get("subject_id")
    user_id = record.get("user_id")
    outcome = record.get("outcome")
    latency_ms = record.get("latency_ms")
    return TraceEvent(
        trace_id=TraceId(str(record["trace_id"])),
        span_id=SpanId(str(record["span_id"])),
        parent_span_id=SpanId(str(parent_span_id)) if parent_span_id is not None else None,
        kind=TraceEventKind(str(record["kind"])),
        name=str(record["name"]),
        phase=TraceEventPhase(str(record["phase"])),
        subject_id=SubjectId(str(subject_id)) if subject_id is not None else None,
        user_id=UserId(str(user_id)) if user_id is not None else None,
        outcome=TraceOutcome(str(outcome)) if outcome is not None else None,
        latency_ms=latency_ms if isinstance(latency_ms, int) else None,
        attributes=_trace_attributes(record.get("attributes")),
    )


def _trace_attributes(raw: object) -> TraceAttributes:
    if not isinstance(raw, dict):
        return {}
    attributes: TraceAttributes = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            continue
        if isinstance(value, str | int | bool) or value is None:
            attributes[key] = value
    return attributes


def _span_from_event(event: TraceEvent) -> QueryableTraceSpan:
    return QueryableTraceSpan(
        trace_id=event.trace_id,
        span_id=event.span_id,
        parent_span_id=event.parent_span_id,
        kind=event.kind,
        name=event.name,
        subject_id=event.subject_id,
        user_id=event.user_id,
        outcome=event.outcome,
        latency_ms=event.latency_ms,
        attributes=event.attributes,
    )


def _merge_span(span: QueryableTraceSpan, event: TraceEvent) -> QueryableTraceSpan:
    attributes = dict(span.attributes)
    attributes.update(event.attributes)
    return replace(
        span,
        subject_id=span.subject_id or event.subject_id,
        user_id=span.user_id or event.user_id,
        outcome=event.outcome or span.outcome,
        latency_ms=event.latency_ms if event.latency_ms is not None else span.latency_ms,
        attributes=attributes,
    )


def _with_children(
    span: QueryableTraceSpan,
    children_by_parent: dict[SpanId, list[QueryableTraceSpan]],
    first_seen: dict[SpanId, int],
) -> QueryableTraceSpan:
    children = tuple(
        _with_children(child, children_by_parent, first_seen)
        for child in sorted(
            children_by_parent.get(span.span_id, ()),
            key=lambda item: first_seen[item.span_id],
        )
    )
    return replace(span, children=children)
