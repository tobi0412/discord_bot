"""Unit tests for the LiteLLM-backed TextEmbeddingClient adapter."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from discord_bot.adapters.llm.litellm_embedding_client import (
    MAX_TEXTS_PER_REQUEST,
    LiteLLMTextEmbeddingClient,
)
from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingsCreated,
    TextEmbeddingUnavailable,
)

_MODEL = "openai/text-embedding-3-small"
_MODULE = "discord_bot.adapters.llm.litellm_embedding_client.litellm.aembedding"


async def test_embed_texts_returns_embeddings_in_input_order() -> None:
    client = LiteLLMTextEmbeddingClient(model_alias=_MODEL)
    response = SimpleNamespace(
        data=[
            {"index": 1, "embedding": [0.3, 0.4]},
            {"index": 0, "embedding": [0.1, 0.2]},
        ]
    )
    with patch(_MODULE, new_callable=AsyncMock) as mock_embedding:
        mock_embedding.return_value = response

        result = await client.embed_texts(texts=("uno", "dos"), logical_caller="test")

    assert result == TextEmbeddingsCreated(embeddings=((0.1, 0.2), (0.3, 0.4)))
    mock_embedding.assert_awaited_once_with(model=_MODEL, input=["uno", "dos"])


async def test_embed_texts_returns_unavailable_on_provider_error() -> None:
    client = LiteLLMTextEmbeddingClient(model_alias=_MODEL)
    with patch(_MODULE, new_callable=AsyncMock) as mock_embedding:
        mock_embedding.side_effect = RuntimeError("provider down")

        result = await client.embed_texts(texts=("uno",), logical_caller="test")

    assert result == TextEmbeddingUnavailable()


async def test_embed_texts_returns_unavailable_on_count_mismatch() -> None:
    client = LiteLLMTextEmbeddingClient(model_alias=_MODEL)
    response = SimpleNamespace(data=[{"index": 0, "embedding": [0.1, 0.2]}])
    with patch(_MODULE, new_callable=AsyncMock) as mock_embedding:
        mock_embedding.return_value = response

        result = await client.embed_texts(texts=("uno", "dos"), logical_caller="test")

    assert result == TextEmbeddingUnavailable()


async def test_embed_texts_returns_unavailable_on_malformed_vector() -> None:
    client = LiteLLMTextEmbeddingClient(model_alias=_MODEL)
    response = SimpleNamespace(data=[{"index": 0, "embedding": "not-a-vector"}])
    with patch(_MODULE, new_callable=AsyncMock) as mock_embedding:
        mock_embedding.return_value = response

        result = await client.embed_texts(texts=("uno",), logical_caller="test")

    assert result == TextEmbeddingUnavailable()


async def test_embed_texts_keeps_positional_order_when_indices_are_partial() -> None:
    client = LiteLLMTextEmbeddingClient(model_alias=_MODEL)
    response = SimpleNamespace(
        data=[
            {"embedding": [0.1, 0.2]},
            {"index": 0, "embedding": [0.3, 0.4]},
        ]
    )
    with patch(_MODULE, new_callable=AsyncMock) as mock_embedding:
        mock_embedding.return_value = response

        result = await client.embed_texts(texts=("uno", "dos"), logical_caller="test")

    assert result == TextEmbeddingsCreated(embeddings=((0.1, 0.2), (0.3, 0.4)))


async def test_embed_texts_returns_unavailable_on_duplicate_indices() -> None:
    client = LiteLLMTextEmbeddingClient(model_alias=_MODEL)
    response = SimpleNamespace(
        data=[
            {"index": 0, "embedding": [0.1, 0.2]},
            {"index": 0, "embedding": [0.3, 0.4]},
        ]
    )
    with patch(_MODULE, new_callable=AsyncMock) as mock_embedding:
        mock_embedding.return_value = response

        result = await client.embed_texts(texts=("uno", "dos"), logical_caller="test")

    assert result == TextEmbeddingUnavailable()


async def test_embed_texts_batches_large_inputs() -> None:
    client = LiteLLMTextEmbeddingClient(model_alias=_MODEL)
    texts = tuple(f"texto-{number}" for number in range(MAX_TEXTS_PER_REQUEST + 1))

    def _batch_response(*, model: str, input: list[str]) -> SimpleNamespace:
        return SimpleNamespace(
            data=[
                {"index": position, "embedding": [float(len(text))]}
                for position, text in enumerate(input)
            ]
        )

    with patch(_MODULE, new_callable=AsyncMock) as mock_embedding:
        mock_embedding.side_effect = _batch_response

        result = await client.embed_texts(texts=texts, logical_caller="test")

    assert mock_embedding.await_count == 2
    assert isinstance(result, TextEmbeddingsCreated)
    assert len(result.embeddings) == len(texts)
    assert result.embeddings[-1] == (float(len(texts[-1])),)


async def test_embed_texts_short_circuits_on_empty_input() -> None:
    client = LiteLLMTextEmbeddingClient(model_alias=_MODEL)
    with patch(_MODULE, new_callable=AsyncMock) as mock_embedding:
        result = await client.embed_texts(texts=(), logical_caller="test")

    assert result == TextEmbeddingsCreated(embeddings=())
    mock_embedding.assert_not_awaited()
