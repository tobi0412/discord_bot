"""Outbound LLM adapter: LiteLLM integration behind domain ports."""

from discord_bot.adapters.llm.litellm_client import LiteLLMClient
from discord_bot.adapters.llm.litellm_embedding_client import LiteLLMTextEmbeddingClient

__all__ = ["LiteLLMClient", "LiteLLMTextEmbeddingClient"]
