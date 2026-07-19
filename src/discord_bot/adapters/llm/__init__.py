"""LLM / embedding adapters: OpenAI-compatible clients at the LiteLLM proxy."""

from discord_bot.adapters.llm.model_clients import (
    ChatModelCrisisLevelLlm,
    OpenAITextEmbeddingClient,
    build_openai_embeddings,
)

__all__ = [
    "ChatModelCrisisLevelLlm",
    "OpenAITextEmbeddingClient",
    "build_openai_embeddings",
]
