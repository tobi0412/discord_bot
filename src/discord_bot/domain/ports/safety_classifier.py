"""Safety classifier port — crisis level on every inbound student message."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from discord_bot.domain.models import CrisisLevel


@dataclass(frozen=True, slots=True)
class SafetyClassification:
    """Assigned crisis level for one inbound message."""

    crisis_level: CrisisLevel

    def assigned_crisis_level(self) -> CrisisLevel | None:
        return self.crisis_level


@dataclass(frozen=True, slots=True)
class SafetyClassificationUnavailable:
    """Classifier could not run; fail closed for the turn."""

    def assigned_crisis_level(self) -> CrisisLevel | None:
        return None


SafetyClassificationResult = SafetyClassification | SafetyClassificationUnavailable


class SafetyClassifier(Protocol):
    """Assign crisis_level on inbound student messages."""

    async def classify(self, *, message: str) -> SafetyClassificationResult:
        """Return crisis level or unavailable."""
