"""Application entry point."""

from __future__ import annotations

import sys
from datetime import timedelta

from pydantic import ValidationError

from discord_bot.adapters.discord import DiscordClient, DiscordOutboundDispatcher
from discord_bot.adapters.llm import LiteLLMClient
from discord_bot.application.agents.a1_coordinator import A1Coordinator
from discord_bot.application.pipeline.student_turn import student_turn
from discord_bot.domain.ports.llm_client import LLMClient
from discord_bot.domain.ports.memory_store import MemoryStore
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.infrastructure.memory_store import (
    DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    InProcessMemoryStore,
)
from discord_bot.infrastructure.safety_classifier import HybridSafetyClassifier
from discord_bot.settings import AppSettings


def build_llm_client(settings: AppSettings | None = None) -> LLMClient:
    """Construct the production LLMClient from environment configuration."""
    try:
        resolved = settings or AppSettings()
    except ValidationError as exc:
        raise RuntimeError("LITELLM_MODEL_DEFAULT is required") from exc
    return LiteLLMClient(model_alias=resolved.litellm_model_default)


def build_outbound_dispatcher(
    *,
    discord_client: DiscordClient,
    subject_registry: SubjectRegistry,
) -> OutboundDispatcher:
    """Construct the Discord writer without owning client lifecycle."""
    return DiscordOutboundDispatcher(
        client=discord_client,
        subject_registry=subject_registry,
    )


def build_memory_store(
    *,
    session_inactivity_timeout: timedelta = DEFAULT_SESSION_INACTIVITY_TIMEOUT,
) -> MemoryStore:
    """Construct the volatile runtime MemoryStore."""
    return InProcessMemoryStore(session_inactivity_timeout=session_inactivity_timeout)


def main() -> None:
    """Minimal entry point — proves package layout without live Discord."""
    llm_client = build_llm_client()
    safety_classifier = HybridSafetyClassifier(llm_client)
    a1_coordinator = A1Coordinator(llm_client)
    memory_store = build_memory_store()

    print("discord-bot skeleton ready")
    print("Package layout: domain / application / adapters / infrastructure")
    print("Student turn pipeline:", student_turn.__name__)
    print("Safety classifier:", safety_classifier.__class__.__name__)
    print("A1 coordinator:", a1_coordinator.__class__.__name__)
    print("Memory store:", memory_store.__class__.__name__)
    print("LLM client:", llm_client.__class__.__name__)


def run() -> int:
    """Run the entry point and return an exit code."""
    main()
    return 0


if __name__ == "__main__":
    sys.exit(run())
