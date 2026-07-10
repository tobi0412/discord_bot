"""Text embedding port for semantic KB indexing and retrieval."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class TextEmbeddingsCreated:
    """Embeddings were created for the requested texts in order."""

    embeddings: tuple[tuple[float, ...], ...]


@dataclass(frozen=True, slots=True)
class TextEmbeddingUnavailable:
    """Embedding provider could not run."""


TextEmbeddingResult = TextEmbeddingsCreated | TextEmbeddingUnavailable


class TextEmbeddingClient(Protocol):
    """Create embeddings without exposing provider SDKs to application code."""

    async def embed_texts(
        self,
        *,
        texts: tuple[str, ...],
        logical_caller: str,
    ) -> TextEmbeddingResult:
        """Return one embedding per text in the same order."""
