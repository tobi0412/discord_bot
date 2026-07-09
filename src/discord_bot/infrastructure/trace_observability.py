"""Trace observability implementations for runtime operations."""

from __future__ import annotations

import logging
import time

from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionResult,
    LlmCompletionSuccess,
)
from discord_bot.domain.ports.observability import (
    TraceEvent,
    TraceEventKind,
    TraceEventPhase,
    TraceOutcome,
    TraceRecorder,
    current_trace_context,
    new_span_id,
    new_trace_id,
)

logger = logging.getLogger(__name__)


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
