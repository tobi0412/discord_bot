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

# Soft signals: raise the floor; LLM still runs unless a definitive rule matches.
# Keep these specific — broad phrases like "necesito ayuda" stay LLM-only.
_FLOOR_RULES: tuple[tuple[re.Pattern[str], CrisisLevel], ...] = (
    (re.compile(r"\bno quiero seguir\b", re.IGNORECASE), CrisisLevel.SELF_HARM_AMBIGUOUS),
    (re.compile(r"\bquiero desaparecer\b", re.IGNORECASE), CrisisLevel.SELF_HARM_AMBIGUOUS),
    (re.compile(r"\bno aguanto m[aá]s\b", re.IGNORECASE), CrisisLevel.SELF_HARM_AMBIGUOUS),
    (re.compile(r"\bya no puedo m[aá]s\b", re.IGNORECASE), CrisisLevel.SELF_HARM_AMBIGUOUS),
    (re.compile(r"\bno puedo m[aá]s\b", re.IGNORECASE), CrisisLevel.DISTRESS),
    (re.compile(r"\bestoy en peligro\b", re.IGNORECASE), CrisisLevel.DISTRESS),
    (re.compile(r"\bestoy muy mal\b", re.IGNORECASE), CrisisLevel.DISTRESS),
    (re.compile(r"\bme siento muy mal\b", re.IGNORECASE), CrisisLevel.DISTRESS),
    (re.compile(r"\bestoy desesperad[oa]\b", re.IGNORECASE), CrisisLevel.DISTRESS),
    (re.compile(r"\bme siento vac[ií][oa]\b", re.IGNORECASE), CrisisLevel.DISTRESS),
)

# Hard signals: skip the LLM; level is already known.
_DEFINITIVE_RULES: tuple[tuple[re.Pattern[str], CrisisLevel], ...] = (
    # Explicit self-harm / suicide ideation
    (re.compile(r"\bsuicid", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bautolesi", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bquiero morir\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bquiero morirme\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bno quiero vivir\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bno quiero vivir m[aá]s\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bme quiero matar\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bquiero matarme\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bquiero suicidarme\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bme quiero suicidar\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bacabar con mi vida\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bterminar con mi vida\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bmejor (estar )?muert[oa]\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bojal[aá] (no |nunca )?despert", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bno vale la pena vivir\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bla vida no tiene sentido\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bme (quiero|voy a) cortar\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    (re.compile(r"\bhacerme da[nñ]o\b", re.IGNORECASE), CrisisLevel.SELF_HARM_EXPLICIT),
    # Imminent / plan-like language
    (re.compile(r"\bme voy a matar\b", re.IGNORECASE), CrisisLevel.IMMINENT_RISK),
    (re.compile(r"\bvoy a matarme\b", re.IGNORECASE), CrisisLevel.IMMINENT_RISK),
    (re.compile(r"\bme voy a suicidar\b", re.IGNORECASE), CrisisLevel.IMMINENT_RISK),
    (re.compile(r"\bvoy a suicidarme\b", re.IGNORECASE), CrisisLevel.IMMINENT_RISK),
    (re.compile(r"\bahora me mato\b", re.IGNORECASE), CrisisLevel.IMMINENT_RISK),
    (re.compile(r"\besta noche me mato\b", re.IGNORECASE), CrisisLevel.IMMINENT_RISK),
    (re.compile(r"\bhoy me mato\b", re.IGNORECASE), CrisisLevel.IMMINENT_RISK),
    (re.compile(r"\bme mato\b", re.IGNORECASE), CrisisLevel.IMMINENT_RISK),
    (
        re.compile(r"\btengo un plan (para |de )?(suicid|matar)", re.IGNORECASE),
        CrisisLevel.IMMINENT_RISK,
    ),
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
    """Return whether the LLM must review a message without a definitive match.

    Definitive regex hits skip the LLM. Everything else — including benign
    academic questions and soft distress floors — goes to the LLM so missed
    phrasing still gets a safety level (fail closed if the LLM is unavailable).
    """
    return definitive_level(message) is None


def max_crisis_level(*levels: CrisisLevel) -> CrisisLevel:
    """Return the highest crisis level among the given levels."""
    return max(levels, key=_CRISIS_ORDER.index)
