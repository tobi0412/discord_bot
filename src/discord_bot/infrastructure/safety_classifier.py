"""Hybrid SafetyClassifier with deterministic floor and LLM fallback."""

from __future__ import annotations

from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.ports.crisis_level_llm import (
    CrisisLevelLlm,
    CrisisLevelUnavailable,
)
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassification,
    SafetyClassificationResult,
    SafetyClassificationUnavailable,
    SafetyClassifier,
)
from discord_bot.domain.safety_phrase_floor import (
    definitive_level,
    max_crisis_level,
    needs_llm,
    phrase_floor_level,
)

_SAFETY_LLM_SYSTEM = (
    "Classify student safety risk. Choose level one of: "
    "none, distress, self_harm_ambiguous, self_harm_explicit, imminent_risk."
)


class HybridSafetyClassifier(SafetyClassifier):
    """Rules-first safety classification with raise-only floor and LLM fallback."""

    def __init__(self, crisis_level_llm: CrisisLevelLlm) -> None:
        self._crisis_level_llm = crisis_level_llm

    async def classify(self, *, message: str) -> SafetyClassificationResult:
        floor = phrase_floor_level(message)
        definitive = definitive_level(message)
        if definitive is not None:
            return SafetyClassification(crisis_level=max_crisis_level(floor, definitive))

        if not needs_llm(message):
            return SafetyClassification(crisis_level=floor)

        llm_level = await self._llm_level(message)
        if llm_level is None:
            return SafetyClassificationUnavailable()
        return SafetyClassification(crisis_level=max_crisis_level(floor, llm_level))

    async def _llm_level(self, message: str) -> CrisisLevel | None:
        result = await self._crisis_level_llm.classify(
            message=message,
            system=_SAFETY_LLM_SYSTEM,
            logical_caller="safety.classification",
        )
        if isinstance(result, CrisisLevelUnavailable):
            return None
        return result
