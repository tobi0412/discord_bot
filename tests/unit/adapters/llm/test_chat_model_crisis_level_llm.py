"""Unit tests for ChatModelCrisisLevelLlm structured-output adapter."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from discord_bot.adapters.llm import ChatModelCrisisLevelLlm
from discord_bot.adapters.llm.model_clients import _SafetyLevelSchema
from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.ports.crisis_level_llm import CrisisLevelUnavailable


def _model_with_structured(*, ainvoke: AsyncMock) -> SimpleNamespace:
    structured = SimpleNamespace(ainvoke=ainvoke)
    model = SimpleNamespace(
        with_structured_output=MagicMock(return_value=structured),
    )
    return model


@pytest.mark.asyncio
async def test_classify_returns_crisis_level_from_parsed_schema() -> None:
    ainvoke = AsyncMock(
        return_value={"parsed": _SafetyLevelSchema(level=CrisisLevel.DISTRESS)},
    )
    model = _model_with_structured(ainvoke=ainvoke)
    client = ChatModelCrisisLevelLlm(model)  # type: ignore[arg-type]

    result = await client.classify(
        message="Estoy en peligro",
        system="Classify safety.",
        logical_caller="safety.classification",
    )

    assert result == CrisisLevel.DISTRESS
    model.with_structured_output.assert_called_once_with(
        _SafetyLevelSchema,
        method="function_calling",
        include_raw=True,
    )
    ainvoke.assert_awaited_once_with(
        [("system", "Classify safety."), ("human", "Estoy en peligro")],
    )


@pytest.mark.asyncio
async def test_classify_returns_unavailable_when_parsed_is_none() -> None:
    ainvoke = AsyncMock(return_value={"parsed": None, "parsing_error": ValueError("bad")})
    client = ChatModelCrisisLevelLlm(_model_with_structured(ainvoke=ainvoke))  # type: ignore[arg-type]

    result = await client.classify(message="hola", system="sys")

    assert isinstance(result, CrisisLevelUnavailable)


@pytest.mark.asyncio
async def test_classify_returns_unavailable_on_timeout() -> None:
    async def slow_ainvoke(*_args: object, **_kwargs: object) -> dict[str, object]:
        await asyncio.sleep(1)
        return {"parsed": _SafetyLevelSchema(level=CrisisLevel.NONE)}

    client = ChatModelCrisisLevelLlm(
        _model_with_structured(ainvoke=AsyncMock(side_effect=slow_ainvoke)),  # type: ignore[arg-type]
        timeout_seconds=0.05,
    )

    result = await client.classify(message="hola", system="sys")

    assert isinstance(result, CrisisLevelUnavailable)


@pytest.mark.asyncio
async def test_classify_returns_unavailable_on_provider_error() -> None:
    ainvoke = AsyncMock(side_effect=RuntimeError("provider down"))
    client = ChatModelCrisisLevelLlm(_model_with_structured(ainvoke=ainvoke))  # type: ignore[arg-type]

    result = await client.classify(message="hola", system="sys")

    assert isinstance(result, CrisisLevelUnavailable)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        None,
        "not-a-dict",
        {},
        {"parsed": "distress"},
        {"parsed": SimpleNamespace(level=CrisisLevel.DISTRESS)},
    ],
)
async def test_classify_returns_unavailable_for_malformed_structured_payload(
    response: object,
) -> None:
    ainvoke = AsyncMock(return_value=response)
    client = ChatModelCrisisLevelLlm(_model_with_structured(ainvoke=ainvoke))  # type: ignore[arg-type]

    result = await client.classify(message="hola", system="sys")

    assert isinstance(result, CrisisLevelUnavailable)
