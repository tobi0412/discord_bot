"""In-memory text embedding fake for tests."""

from __future__ import annotations

from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingClient,
    TextEmbeddingResult,
    TextEmbeddingsCreated,
    TextEmbeddingUnavailable,
)


class FakeTextEmbeddingClient(TextEmbeddingClient):
    """Returns deterministic small embeddings for texts."""

    def __init__(self, *, unavailable: bool = False) -> None:
        self._unavailable = unavailable
        self.requests: list[tuple[tuple[str, ...], str]] = []

    async def embed_texts(
        self,
        *,
        texts: tuple[str, ...],
        logical_caller: str,
    ) -> TextEmbeddingResult:
        self.requests.append((texts, logical_caller))
        if self._unavailable:
            return TextEmbeddingUnavailable()
        return TextEmbeddingsCreated(
            embeddings=tuple(_embedding_for_text(text) for text in texts),
        )


def _embedding_for_text(text: str) -> tuple[float, ...]:
    normalized = text.lower()
    return (
        float(normalized.count("límite") + normalized.count("limite")),
        float(normalized.count("serie")),
        float(len(text)),
    )
