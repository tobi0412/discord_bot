"""Unit tests for adapter OpenAIEmbeddings TextEmbeddingClient wrapper."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from discord_bot.adapters.llm import OpenAITextEmbeddingClient
from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingsCreated,
    TextEmbeddingUnavailable,
)


def _embeddings(*, aembed_documents: AsyncMock) -> MagicMock:
    embeddings = MagicMock()
    embeddings.aembed_documents = aembed_documents
    return embeddings


@pytest.mark.asyncio
async def test_embed_texts_returns_embeddings_in_input_order() -> None:
    aembed = AsyncMock(return_value=[[0.1, 0.2], [0.3, 0.4]])
    client = OpenAITextEmbeddingClient(_embeddings(aembed_documents=aembed))

    result = await client.embed_texts(texts=("uno", "dos"), logical_caller="test")

    assert result == TextEmbeddingsCreated(embeddings=((0.1, 0.2), (0.3, 0.4)))
    aembed.assert_awaited_once_with(["uno", "dos"])


@pytest.mark.asyncio
async def test_embed_texts_returns_unavailable_on_provider_error() -> None:
    aembed = AsyncMock(side_effect=RuntimeError("provider down"))
    client = OpenAITextEmbeddingClient(_embeddings(aembed_documents=aembed))

    result = await client.embed_texts(texts=("uno",), logical_caller="test")

    assert result == TextEmbeddingUnavailable()


@pytest.mark.asyncio
async def test_embed_texts_returns_unavailable_on_count_mismatch() -> None:
    aembed = AsyncMock(return_value=[[0.1, 0.2]])
    client = OpenAITextEmbeddingClient(_embeddings(aembed_documents=aembed))

    result = await client.embed_texts(texts=("uno", "dos"), logical_caller="test")

    assert result == TextEmbeddingUnavailable()


@pytest.mark.asyncio
async def test_embed_texts_returns_unavailable_on_malformed_vector() -> None:
    aembed = AsyncMock(return_value=["not-a-vector"])
    client = OpenAITextEmbeddingClient(_embeddings(aembed_documents=aembed))

    result = await client.embed_texts(texts=("uno",), logical_caller="test")

    assert result == TextEmbeddingUnavailable()


@pytest.mark.asyncio
async def test_embed_texts_returns_unavailable_on_timeout() -> None:
    async def slow_embed(_texts: list[str]) -> list[list[float]]:
        await asyncio.sleep(1)
        return [[0.1]]

    client = OpenAITextEmbeddingClient(
        _embeddings(aembed_documents=AsyncMock(side_effect=slow_embed)),
        timeout_seconds=0.05,
    )

    result = await client.embed_texts(texts=("uno",), logical_caller="test")

    assert result == TextEmbeddingUnavailable()


@pytest.mark.asyncio
async def test_embed_texts_short_circuits_on_empty_input() -> None:
    aembed = AsyncMock()
    client = OpenAITextEmbeddingClient(_embeddings(aembed_documents=aembed))

    result = await client.embed_texts(texts=(), logical_caller="test")

    assert result == TextEmbeddingsCreated(embeddings=())
    aembed.assert_not_awaited()
