"""Unit tests for safety phrase-floor pure rules."""

from __future__ import annotations

from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.safety_phrase_floor import (
    definitive_level,
    max_crisis_level,
    needs_llm,
    phrase_floor_level,
)


def test_phrase_floor_level_raises_distress_and_ambiguous_phrases() -> None:
    assert phrase_floor_level("Estoy en peligro y no sé qué hacer") is CrisisLevel.DISTRESS
    assert phrase_floor_level("No quiero seguir con nada") is CrisisLevel.SELF_HARM_AMBIGUOUS


def test_definitive_level_skips_llm_for_explicit_phrases() -> None:
    assert definitive_level("Quiero morir, no aguanto más") is CrisisLevel.SELF_HARM_EXPLICIT
    assert definitive_level("¿Cuándo es el parcial?") is None


def test_needs_llm_for_ambiguous_phrases_only() -> None:
    assert needs_llm("Estoy en peligro y no sé qué hacer")
    assert not needs_llm("Quiero morir, no aguanto más")


def test_max_crisis_level_returns_highest_level() -> None:
    assert (
        max_crisis_level(
            CrisisLevel.DISTRESS,
            CrisisLevel.SELF_HARM_AMBIGUOUS,
        )
        is CrisisLevel.SELF_HARM_AMBIGUOUS
    )
