"""Unit tests for trace observability infrastructure."""

from __future__ import annotations

import pytest

from discord_bot.application.observability import trace_span
from discord_bot.domain.models import SubjectId, UserId
from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionResult,
    LlmCompletionSuccess,
    LlmCompletionUnavailable,
)
from discord_bot.domain.ports.observability import (
    SpanId,
    TraceEvent,
    TraceEventKind,
    TraceEventPhase,
    TraceId,
    TraceOutcome,
)
from discord_bot.infrastructure.trace_observability import (
    JsonlTraceReader,
    JsonlTraceRecorder,
    ObservedLLMClient,
)
from tests.fakes.llm_client import FakeLLMClient
from tests.fakes.trace_recorder import FakeTraceRecorder


@pytest.mark.asyncio
async def test_observed_llm_client_records_metadata_without_prompt_content() -> None:
    recorder = FakeTraceRecorder()
    client = ObservedLLMClient(
        inner=FakeLLMClient(default_response="respuesta"),
        trace_recorder=recorder,
        model_alias="openai/test",
    )

    result = await client.complete(
        LlmCompletionRequest(
            prompt="texto privado",
            system="sistema privado",
            logical_caller="a2.tutor_answer",
        )
    )

    assert isinstance(result, LlmCompletionSuccess)
    assert [event.phase for event in recorder.events] == [
        TraceEventPhase.STARTED,
        TraceEventPhase.FINISHED,
    ]
    finished = recorder.events[1]
    assert finished.kind == TraceEventKind.LLM
    assert finished.name == "a2.tutor_answer"
    assert finished.outcome == TraceOutcome.OK
    assert finished.attributes["model_alias"] == "openai/test"
    assert finished.attributes["prompt_chars"] == len("texto privado")
    assert finished.attributes["system_chars"] == len("sistema privado")
    assert finished.attributes["completion_chars"] == len("respuesta")
    assert finished.attributes["captures_content"] is False
    assert "texto privado" not in str(finished.attributes)
    assert "respuesta" not in str(finished.attributes)


@pytest.mark.asyncio
async def test_observed_llm_client_records_unavailable_without_changing_result() -> None:
    recorder = FakeTraceRecorder()
    client = ObservedLLMClient(
        inner=FakeLLMClient(unavailable=True),
        trace_recorder=recorder,
        model_alias="openai/test",
    )

    result = await client.complete(
        LlmCompletionRequest(prompt="hola", logical_caller="safety.classification")
    )

    assert isinstance(result, LlmCompletionUnavailable)
    assert recorder.events[-1].outcome == TraceOutcome.UNAVAILABLE


@pytest.mark.asyncio
async def test_trace_recorder_failure_does_not_break_llm_call() -> None:
    client = ObservedLLMClient(
        inner=FakeLLMClient(default_response="ok"),
        trace_recorder=FakeTraceRecorder(fail=True),
        model_alias="openai/test",
    )

    result = await client.complete(LlmCompletionRequest(prompt="hola"))

    assert isinstance(result, LlmCompletionSuccess)


@pytest.mark.asyncio
async def test_observed_llm_client_records_failed_exception_before_reraising() -> None:
    recorder = FakeTraceRecorder()
    client = ObservedLLMClient(
        inner=_RaisingLLMClient(),
        trace_recorder=recorder,
        model_alias="openai/test",
    )

    with pytest.raises(RuntimeError, match="boom"):
        await client.complete(LlmCompletionRequest(prompt="hola"))

    assert recorder.events[-1].outcome == TraceOutcome.FAILED


def test_jsonl_trace_recorder_persists_metadata_and_builds_span_tree(tmp_path) -> None:
    path = tmp_path / "agent-traces.jsonl"
    recorder = JsonlTraceRecorder(path)
    trace_id = TraceId("trace-1")
    root_span = SpanId("root")
    llm_span = SpanId("llm")

    recorder.record(
        TraceEvent(
            trace_id=trace_id,
            span_id=root_span,
            parent_span_id=None,
            kind=TraceEventKind.STUDENT_TURN,
            name="student_turn",
            phase=TraceEventPhase.STARTED,
            subject_id=SubjectId("algebra"),
            user_id=UserId("student-1"),
            attributes={"message_chars": 23},
        )
    )
    recorder.record(
        TraceEvent(
            trace_id=trace_id,
            span_id=llm_span,
            parent_span_id=root_span,
            kind=TraceEventKind.LLM,
            name="a2.tutor_answer",
            phase=TraceEventPhase.FINISHED,
            outcome=TraceOutcome.OK,
            latency_ms=12,
            attributes={
                "logical_caller": "a2.tutor_answer",
                "model_alias": "openai/test",
                "prompt_chars": 23,
                "completion_chars": 9,
                "captures_content": False,
            },
        )
    )
    recorder.record(
        TraceEvent(
            trace_id=trace_id,
            span_id=root_span,
            parent_span_id=None,
            kind=TraceEventKind.STUDENT_TURN,
            name="student_turn",
            phase=TraceEventPhase.FINISHED,
            outcome=TraceOutcome.OK,
            latency_ms=20,
            subject_id=SubjectId("algebra"),
            user_id=UserId("student-1"),
            attributes={"message_chars": 23},
        )
    )

    reader = JsonlTraceReader(path)
    assert reader.trace_ids() == (trace_id,)
    tree = reader.span_tree(trace_id)

    assert len(tree) == 1
    root = tree[0]
    assert root.name == "student_turn"
    assert root.outcome == TraceOutcome.OK
    assert root.children[0].name == "a2.tutor_answer"
    assert root.children[0].attributes["logical_caller"] == "a2.tutor_answer"
    assert "privado" not in str(reader.events())


@pytest.mark.asyncio
async def test_jsonl_reader_shows_observed_llm_as_nested_span(tmp_path) -> None:
    path = tmp_path / "agent-traces.jsonl"
    recorder = JsonlTraceRecorder(path)
    client = ObservedLLMClient(
        inner=FakeLLMClient(default_response="respuesta privada"),
        trace_recorder=recorder,
        model_alias="openai/test",
    )

    with trace_span(recorder, kind=TraceEventKind.STUDENT_TURN, name="student_turn"):
        await client.complete(
            LlmCompletionRequest(
                prompt="prompt privado",
                system="sistema privado",
                logical_caller="a2.tutor_answer",
            )
        )

    reader = JsonlTraceReader(path)
    tree = reader.span_tree(reader.trace_ids()[0])

    assert tree[0].name == "student_turn"
    assert tree[0].children[0].name == "a2.tutor_answer"
    assert tree[0].children[0].attributes["logical_caller"] == "a2.tutor_answer"
    raw_trace = path.read_text(encoding="utf-8")
    assert "prompt privado" not in raw_trace
    assert "respuesta privada" not in raw_trace


def test_jsonl_trace_reader_filters_events_by_trace_id(tmp_path) -> None:
    path = tmp_path / "agent-traces.jsonl"
    recorder = JsonlTraceRecorder(path)
    recorder.record(
        TraceEvent(
            trace_id=TraceId("trace-1"),
            span_id=SpanId("span-1"),
            parent_span_id=None,
            kind=TraceEventKind.ROUTING,
            name="agent_routing",
            phase=TraceEventPhase.FINISHED,
        )
    )
    recorder.record(
        TraceEvent(
            trace_id=TraceId("trace-2"),
            span_id=SpanId("span-2"),
            parent_span_id=None,
            kind=TraceEventKind.SAFETY,
            name="safety_monitor",
            phase=TraceEventPhase.FINISHED,
        )
    )

    events = JsonlTraceReader(path).events(trace_id=TraceId("trace-2"))

    assert len(events) == 1
    assert events[0].trace_id == "trace-2"


class _RaisingLLMClient(LLMClient):
    async def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        del request
        raise RuntimeError("boom")
