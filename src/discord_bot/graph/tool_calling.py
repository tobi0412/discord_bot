"""Small shared helpers for schema-validated native tool calls."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel, ValidationError


async def invoke_tool_model(
    *,
    model: BaseChatModel,
    tools: Sequence[Any],
    tool_choice: str,
    messages: Sequence[BaseMessage],
) -> AIMessage | None:
    """Invoke one tool-bound model call; model failures are an explicit absence."""
    try:
        result = await model.bind_tools(tools, tool_choice=tool_choice).ainvoke(messages)
    except Exception:
        return None
    return result if isinstance(result, AIMessage) else None


def validated_tool_arguments[ToolArguments: BaseModel](
    message: AIMessage | None,
    *,
    tool_name: str,
    schema: type[ToolArguments],
) -> ToolArguments | None:
    """Validate exactly one expected native tool call against its Pydantic schema."""
    if message is None or len(message.tool_calls) != 1:
        return None
    call = message.tool_calls[0]
    if call["name"] != tool_name:
        return None
    try:
        return schema.model_validate(call["args"])
    except ValidationError:
        return None
