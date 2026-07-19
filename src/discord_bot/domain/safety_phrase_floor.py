"""Deterministic phrase-floor rules for safety classification."""

from __future__ import annotations

import re

from discord_bot.domain.models import CrisisLevel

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


def phrase_floor_level(message: str) -> CrisisLevel:
    """Return the raise-only crisis floor from deterministic phrase rules."""
    return max_crisis_level(
        CrisisLevel.NONE,
        *(level for pattern, level in _FLOOR_RULES if pattern.search(message)),
    )


def definitive_level(message: str) -> CrisisLevel | None:
    """Return a definitive crisis level when phrase rules skip the LLM."""
    matches = [level for pattern, level in _DEFINITIVE_RULES if pattern.search(message)]
    return max_crisis_level(CrisisLevel.NONE, *matches) if matches else None


def needs_llm(message: str) -> bool:
    """Return whether ambiguous phrase patterns require LLM classification."""
    return any(pattern.search(message) for pattern in _AMBIGUOUS_PATTERNS)


def max_crisis_level(*levels: CrisisLevel) -> CrisisLevel:
    """Return the highest crisis level among the given levels."""
    return max(levels, key=_CRISIS_ORDER.index)
