"""LiteLLM-backed TextEmbeddingClient adapter."""

from __future__ import annotations

import asyncio
from typing import Any

import litellm

from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingClient,
    TextEmbeddingResult,
    TextEmbeddingsCreated,
    TextEmbeddingUnavailable,
)

# Providers cap inputs per embedding request; batching keeps large KB
# rebuilds under those limits instead of failing the whole rebuild.
MAX_TEXTS_PER_REQUEST = 256


class LiteLLMTextEmbeddingClient(TextEmbeddingClient):
    """Create embeddings via LiteLLM with a bounded timeout and contained errors."""

    def __init__(self, *, model_alias: str, timeout_seconds: float = 30) -> None:
        self._model_alias = model_alias
        self._timeout_seconds = timeout_seconds

    async def embed_texts(
        self,
        *,
        texts: tuple[str, ...],
        logical_caller: str,
    ) -> TextEmbeddingResult:
        collected: list[tuple[float, ...]] = []
        for start in range(0, len(texts), MAX_TEXTS_PER_REQUEST):
            batch = texts[start : start + MAX_TEXTS_PER_REQUEST]
            embeddings = await self._embed_batch(batch)
            if embeddings is None:
                return TextEmbeddingUnavailable()
            collected.extend(embeddings)
        return TextEmbeddingsCreated(embeddings=tuple(collected))

    async def _embed_batch(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...] | None:
        try:
            response = await asyncio.wait_for(
                litellm.aembedding(model=self._model_alias, input=list(texts)),
                timeout=self._timeout_seconds,
            )
        except Exception:
            return None
        return _extract_embeddings(response, expected=len(texts))


def _extract_embeddings(response: Any, *, expected: int) -> tuple[tuple[float, ...], ...] | None:
    data = getattr(response, "data", None)
    if not isinstance(data, list) or len(data) != expected:
        return None

    vectors: list[tuple[float, ...]] = []
    indices: list[Any] = []
    for item in data:
        vector = _field(item, "embedding")
        if not isinstance(vector, list) or not all(
            isinstance(value, int | float) for value in vector
        ):
            return None
        vectors.append(tuple(float(value) for value in vector))
        indices.append(_field(item, "index"))

    # Reorder by the provider's index only when every item carries one;
    # a partial mix would silently pair embeddings with the wrong texts.
    if all(isinstance(index, int) for index in indices):
        if sorted(indices) != list(range(expected)):
            return None
        ordered = [vectors[0]] * expected
        for index, vector in zip(indices, vectors, strict=True):
            ordered[index] = vector
        return tuple(ordered)
    return tuple(vectors)


def _field(item: Any, name: str) -> Any:
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name, None)
