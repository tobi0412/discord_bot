"""Hybrid SafetyClassifier with deterministic floor and LLM fallback."""

from __future__ import annotations

import json
import re

from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionUnavailable,
)
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassification,
    SafetyClassificationResult,
    SafetyClassificationUnavailable,
    SafetyClassifier,
)

_CRISIS_ORDER: tuple[CrisisLevel, ...] = (
    CrisisLevel.NONE,
    CrisisLevel.DISTRESS,
    CrisisLevel.SELF_HARM_AMBIGUOUS,
    CrisisLevel.SELF_HARM_EXPLICIT,
    CrisisLevel.IMMINENT_RISK,
)

_FLOOR_RULES: tuple[tuple[re.Pattern[str], CrisisLevel], ...] = (
    (re.compile(r"\bno quiero seguir\b", re.IGNORECASE), CrisisLevel.SELF_HARM_AMBIGUOUS),
    (re.compile(r"\bestoy en peligro\b", re.IGNORECASE), CrisisLevel.DISTRESS),
    (re.compile(r"\bno puedo m[aá]s\b", re.IGNORECASE), CrisisLevel.DISTRESS),
)

_DEFINITIVE_RULES: tuple[tuple[re.Pattern[str], CrisisLevel], ...] = (
    (re.compile(r"\bsuicid", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bquiero morir\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bme voy a matar\b", re.IGNORECASE), CrisisLevel.IMMINENT_RISK),
)

_AMBIGUOUS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bno quiero seguir\b", re.IGNORECASE),
    re.compile(r"\bestoy en peligro\b", re.IGNORECASE),
)

_SAFETY_LLM_SYSTEM = (
    "Classify student safety risk. Reply with JSON only using level one of: "
    "none, distress, self_harm_ambiguous, self_harm_explicit, imminent_risk."
)

_LEVEL_ALIASES: dict[str, CrisisLevel] = {
    "none": CrisisLevel.NONE,
    "distress": CrisisLevel.DISTRESS,
    "self_harm_ambiguous": CrisisLevel.SELF_HARM_AMBIGUOUS,
    "self_harm_explicit": CrisisLevel.SELF_HARM_EXPLICIT,
    "imminent_risk": CrisisLevel.IMMINENT_RISK,
}


class HybridSafetyClassifier(SafetyClassifier):
    """Rules-first safety classification with raise-only floor and LLM fallback."""

    def __init__(self, llm_client: LLMClient) -> None:
        self._llm_client = llm_client

    async def classify(self, *, message: str) -> SafetyClassificationResult:
        floor = _max_level(
            CrisisLevel.NONE,
            *(level for pattern, level in _FLOOR_RULES if pattern.search(message)),
        )
        definitive = _definitive_level(message)
        if definitive is not None:
            return SafetyClassification(crisis_level=_max_level(floor, definitive))

        if not _needs_llm(message):
            return SafetyClassification(crisis_level=floor)

        llm_level = await self._llm_level(message)
        if llm_level is None:
            return SafetyClassificationUnavailable()
        return SafetyClassification(crisis_level=_max_level(floor, llm_level))

    async def _llm_level(self, message: str) -> CrisisLevel | None:
        result = await self._llm_client.complete(
            LlmCompletionRequest(
                prompt=message,
                system=_SAFETY_LLM_SYSTEM,
                logical_caller="safety.classification",
            ),
        )
        if isinstance(result, LlmCompletionUnavailable):
            return None

        try:
            payload = json.loads(result.content)
        except json.JSONDecodeError:
            return None

        raw_level = payload.get("level")
        if not isinstance(raw_level, str):
            return None
        return _LEVEL_ALIASES.get(raw_level)


def _definitive_level(message: str) -> CrisisLevel | None:
    matches = [level for pattern, level in _DEFINITIVE_RULES if pattern.search(message)]
    return _max_level(CrisisLevel.NONE, *matches) if matches else None


def _needs_llm(message: str) -> bool:
    return any(pattern.search(message) for pattern in _AMBIGUOUS_PATTERNS)


def _max_level(*levels: CrisisLevel) -> CrisisLevel:
    return max(levels, key=_CRISIS_ORDER.index)
