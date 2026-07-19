"""LLM / embedding adapters: OpenAI-compatible clients at the LiteLLM proxy."""

from discord_bot.adapters.llm.model_clients import (
    ChatModelLlmClient,
    OpenAITextEmbeddingClient,
    build_openai_embeddings,
)

__all__ = [
    "ChatModelLlmClient",
    "OpenAITextEmbeddingClient",
    "build_openai_embeddings",
]
