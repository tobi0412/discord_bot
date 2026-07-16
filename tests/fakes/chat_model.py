"""Scripted chat model fake for native tool-calling tests."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage


def _scripted_response(
    *,
    responses: list[AIMessage | Exception],
    invocations: list[object],
    messages: object,
) -> AIMessage:
    invocations.append(messages)
    if not responses:
        raise RuntimeError("No scripted chat-model response remains")
    response = responses.pop(0)
    if isinstance(response, Exception):
        raise response
    return response


class _BoundFakeChatModel:
    def __init__(self, model: FakeToolCallingChatModel) -> None:
        self._model = model

    async def ainvoke(self, messages: object) -> AIMessage:
        return _scripted_response(
            responses=self._model.responses,
            invocations=self._model.invocations,
            messages=messages,
        )


class FakeToolCallingChatModel:
    """Records bound schemas and returns scripted ``AIMessage`` tool calls."""

    def __init__(self, responses: Sequence[AIMessage | Exception]) -> None:
        self.responses = list(responses)
        self.bindings: list[tuple[tuple[object, ...], str | None]] = []
        self.invocations: list[object] = []

    def bind_tools(
        self,
        tools: Sequence[object],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> _BoundFakeChatModel:
        del kwargs
        self.bindings.append((tuple(tools), tool_choice))
        return _BoundFakeChatModel(self)


class FakeChatModel:
    """Records plain invocations and returns scripted ``AIMessage`` responses."""

    def __init__(self, responses: Sequence[AIMessage | Exception]) -> None:
        self.responses = list(responses)
        self.invocations: list[object] = []

    async def ainvoke(self, messages: object) -> AIMessage:
        return _scripted_response(
            responses=self.responses,
            invocations=self.invocations,
            messages=messages,
        )


def tool_call(name: str, arguments: dict[str, object], *, call_id: str = "call-1") -> AIMessage:
    """Build one native tool-call response."""
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": name,
                "args": arguments,
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )


def tool_calls(
    *calls: tuple[str, dict[str, object]],
) -> AIMessage:
    """Build one response containing multiple native tool calls."""
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": name,
                "args": arguments,
                "id": f"call-{index}",
                "type": "tool_call",
            }
            for index, (name, arguments) in enumerate(calls, start=1)
        ],
    )
