"""In-memory SafetyClassifier fake for tests."""

from __future__ import annotations

from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassification,
    SafetyClassificationResult,
    SafetyClassificationUnavailable,
    SafetyClassifier,
)


class FakeSafetyClassifier(SafetyClassifier):
    """Returns a fixed crisis level or unavailable."""

    def __init__(
        self,
        *,
        crisis_level: CrisisLevel = CrisisLevel.NONE,
        unavailable: bool = False,
    ) -> None:
        self._crisis_level = crisis_level
        self._unavailable = unavailable

    async def classify(self, *, message: str) -> SafetyClassificationResult:
        del message
        if self._unavailable:
            return SafetyClassificationUnavailable()
        return SafetyClassification(crisis_level=self._crisis_level)
