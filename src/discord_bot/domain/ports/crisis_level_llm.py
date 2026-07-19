"""Crisis-level LLM port — typed ambiguous-case leg for SafetyClassifier."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from discord_bot.domain.models import CrisisLevel


@dataclass(frozen=True, slots=True)
class CrisisLevelUnavailable:
    """Model call could not complete or parse a crisis level."""


class CrisisLevelLlm(Protocol):
    """Classify ambiguous student messages into a ``CrisisLevel``."""

    async def classify(
        self,
        *,
        message: str,
        system: str,
        logical_caller: str | None = None,
    ) -> CrisisLevel | CrisisLevelUnavailable:
        """Return a typed level, or unavailable on transport/parse failure."""
