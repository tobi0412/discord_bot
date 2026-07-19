"""ChatOpenAI / OpenAIEmbeddings adapters behind domain LLM and embedding ports.

Transport errors and blank / malformed responses map to ``*Unavailable``.
"""

from __future__ import annotations

import asyncio
from typing import Any, Protocol

from langchain_openai import OpenAIEmbeddings

from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingResult,
    TextEmbeddingsCreated,
    TextEmbeddingUnavailable,
)
from discord_bot.domain.ports.llm_client import (
    LlmCompletionRequest,
    LlmCompletionResult,
    LlmCompletionSuccess,
    LlmCompletionUnavailable,
)


class _ChatModelLike(Protocol):
    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any: ...


class ChatModelLlmClient:
    """``LLMClient`` backed by a LangChain chat model (proxy ``ChatOpenAI``)."""

    def __init__(self, model: _ChatModelLike, *, timeout_seconds: float = 30) -> None:
        self._model = model
        self._timeout_seconds = timeout_seconds

    async def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        messages: list[tuple[str, str]] = []
        if request.system is not None:
            messages.append(("system", request.system))
        messages.append(("human", request.prompt))

        try:
            response = await asyncio.wait_for(
                self._model.ainvoke(messages),
                timeout=self._timeout_seconds,
            )
        except Exception:
            return LlmCompletionUnavailable()

        content = getattr(response, "content", None)
        if not isinstance(content, str):
            return LlmCompletionUnavailable()
        stripped = content.strip()
        if not stripped:
            return LlmCompletionUnavailable()
        return LlmCompletionSuccess(content=stripped)


class OpenAITextEmbeddingClient:
    """``TextEmbeddingClient`` backed by ``OpenAIEmbeddings`` at the proxy."""

    def __init__(
        self,
        embeddings: OpenAIEmbeddings,
        *,
        timeout_seconds: float = 30,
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
    timeout_seconds: float = 30,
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
