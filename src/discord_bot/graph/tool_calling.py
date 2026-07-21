"""Small shared helpers for schema-validated native tool calls."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)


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
        logger.exception("invoke_tool_model failed")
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


async def structured_tool_call[ToolArguments: BaseModel](
    *,
    model: BaseChatModel,
    schema: type[ToolArguments],
    messages: Sequence[BaseMessage],
) -> ToolArguments | None:
    """Force one structured output for ``schema`` and return the parsed model.

    Thin fail-closed wrapper around
    ``model.with_structured_output(..., method="function_calling", include_raw=True)``:
    transport / ``ainvoke`` raises and missing or mistyped ``parsed`` become ``None``.
    """
    try:
        structured = model.with_structured_output(
            schema,
            method="function_calling",
            include_raw=True,
        )
        response = await structured.ainvoke(messages)
    except Exception:
        return None
    if not isinstance(response, dict):
        return None
    parsed = response.get("parsed")
    if not isinstance(parsed, schema):
        return None
    return parsed
