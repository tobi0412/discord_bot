"""Scripted chat model fake for native tool-calling tests."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, ValidationError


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


class _StructuredFakeChatModel:
    """Mimic ``with_structured_output(..., include_raw=True)`` over scripted tool calls."""

    def __init__(
        self,
        model: FakeToolCallingChatModel,
        *,
        schema: type[BaseModel],
        tool_name: str,
        include_raw: bool,
    ) -> None:
        self._model = model
        self._schema = schema
        self._tool_name = tool_name
        self._include_raw = include_raw

    async def ainvoke(self, messages: object) -> object:
        raw = _scripted_response(
            responses=self._model.responses,
            invocations=self._model.invocations,
            messages=messages,
        )
        parsed: BaseModel | None = None
        parsing_error: Exception | None = None
        matching = [call for call in raw.tool_calls if call["name"] == self._tool_name]
        if matching:
            try:
                parsed = self._schema.model_validate(matching[0]["args"])
            except ValidationError as exc:
                parsing_error = exc
        elif raw.tool_calls:
            parsing_error = ValueError(
                f"Unknown tool type: {raw.tool_calls[0]['name']!r}. "
                f"Available tools: {self._tool_name}"
            )
        if self._include_raw:
            return {"raw": raw, "parsed": parsed, "parsing_error": parsing_error}
        return parsed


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

    def with_structured_output(
        self,
        schema: type[BaseModel],
        *,
        method: str = "function_calling",
        include_raw: bool = False,
        **kwargs: Any,
    ) -> _StructuredFakeChatModel:
        del kwargs
        tool_name = convert_to_openai_tool(schema)["function"]["name"]
        # Mirror LangChain: structured output still records as a forced tool bind.
        self.bindings.append(((schema,), "any" if method == "function_calling" else tool_name))
        return _StructuredFakeChatModel(
            self,
            schema=schema,
            tool_name=tool_name,
            include_raw=include_raw,
        )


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
