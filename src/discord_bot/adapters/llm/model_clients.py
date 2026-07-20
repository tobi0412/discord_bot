"""ChatOpenAI / OpenAIEmbeddings adapters behind domain crisis-level and embedding ports.

Transport errors and blank / malformed structured responses map to ``*Unavailable``.
"""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

from langchain_openai import OpenAIEmbeddings
from pydantic import BaseModel

from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.ports.crisis_level_llm import CrisisLevelUnavailable
from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingResult,
    TextEmbeddingsCreated,
    TextEmbeddingUnavailable,
)


class _SafetyLevelSchema(BaseModel):
    """Adapter-private structured output for crisis classification."""

    level: CrisisLevel


class _StructuredRunnable(Protocol):
    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any: ...


class _ChatModelLike(Protocol):
    def with_structured_output(self, schema: Any, **kwargs: Any) -> _StructuredRunnable: ...


class ChatModelCrisisLevelLlm:
    """``CrisisLevelLlm`` via forced structured output on proxy ``ChatOpenAI``."""

    def __init__(self, model: _ChatModelLike, *, timeout_seconds: float = 30) -> None:
        self._model = model
        self._timeout_seconds = timeout_seconds

    async def classify(
        self,
        *,
        message: str,
        system: str,
        logical_caller: str | None = None,
    ) -> CrisisLevel | CrisisLevelUnavailable:
        _ = logical_caller
        messages: list[tuple[str, str]] = [("system", system), ("human", message)]

        try:
            structured = self._model.with_structured_output(
                _SafetyLevelSchema,
                method="function_calling",
                include_raw=True,
            )
            response = await asyncio.wait_for(
                structured.ainvoke(messages),
                timeout=self._timeout_seconds,
            )
        except Exception:
            return CrisisLevelUnavailable()

        if not isinstance(response, dict):
            return CrisisLevelUnavailable()
        parsed = response.get("parsed")
        if not isinstance(parsed, _SafetyLevelSchema):
            return CrisisLevelUnavailable()
        return parsed.level


class OpenAITextEmbeddingClient:
    """``TextEmbeddingClient`` backed by ``OpenAIEmbeddings`` at the proxy."""

    def __init__(
        self,
        embeddings: OpenAIEmbeddings,
        *,
        timeout_seconds: float = 120,
    ) -> None:
        self._embeddings = embeddings
        self._timeout_seconds = timeout_seconds

    async def embed_texts(
        self,
        *,
        texts: tuple[str, ...],
        logical_caller: str,
    ) -> TextEmbeddingResult:
        _ = logical_caller  # reserved for tracing; port keeps the parameter
        if not texts:
            return TextEmbeddingsCreated(embeddings=())

        try:
            vectors = await asyncio.wait_for(
                self._embeddings.aembed_documents(list(texts)),
                timeout=self._timeout_seconds,
            )
        except Exception:
            return TextEmbeddingUnavailable()

        if len(vectors) != len(texts):
            return TextEmbeddingUnavailable()

        collected: list[tuple[float, ...]] = []
        for vector in vectors:
            if not isinstance(vector, list) or not all(
                isinstance(value, int | float) for value in vector
            ):
                return TextEmbeddingUnavailable()
            collected.append(tuple(float(value) for value in vector))
        return TextEmbeddingsCreated(embeddings=tuple(collected))


def build_openai_embeddings(
    *,
    model: str,
    base_url: str,
    api_key: str,
    timeout_seconds: float = 120,
    chunk_size: int = 256,
) -> OpenAIEmbeddings:
    """Construct ``OpenAIEmbeddings`` pointed at the LiteLLM proxy."""
    return OpenAIEmbeddings(
        model=model,
        openai_api_base=base_url,
        openai_api_key=api_key,
        request_timeout=timeout_seconds,
        chunk_size=chunk_size,
    )
