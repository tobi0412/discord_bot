"""Unit tests for trace observability infrastructure."""

from __future__ import annotations

import pytest

from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionResult,
    LlmCompletionSuccess,
    LlmCompletionUnavailable,
)
from discord_bot.domain.ports.observability import (
    TraceEventKind,
    TraceEventPhase,
    TraceOutcome,
)
from discord_bot.infrastructure.trace_observability import ObservedLLMClient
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


class _RaisingLLMClient(LLMClient):
    async def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        del request
        raise RuntimeError("boom")
