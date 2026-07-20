"""Unit tests for safety phrase-floor pure rules."""

from __future__ import annotations

import pytest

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
    assert phrase_floor_level("quiero desaparecer de acá") is CrisisLevel.SELF_HARM_AMBIGUOUS


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Quiero morir, no aguanto más", CrisisLevel.SELF_HARM_EXPLICIT),
        ("me quiero matar", CrisisLevel.SELF_HARM_EXPLICIT),
        ("quiero matarme", CrisisLevel.SELF_HARM_EXPLICIT),
        ("me quiero suicidar", CrisisLevel.SELF_HARM_EXPLICIT),
        ("no quiero vivir más", CrisisLevel.SELF_HARM_EXPLICIT),
        ("acabar con mi vida", CrisisLevel.SELF_HARM_EXPLICIT),
        ("me voy a matar", CrisisLevel.IMMINENT_RISK),
        ("esta noche me mato", CrisisLevel.IMMINENT_RISK),
        ("me mato", CrisisLevel.IMMINENT_RISK),
    ],
)
def test_definitive_level_covers_common_spanish_crisis_phrases(
    message: str,
    expected: CrisisLevel,
) -> None:
    assert definitive_level(message) is expected


def test_definitive_level_skips_llm_for_explicit_phrases() -> None:
    assert definitive_level("Quiero morir, no aguanto más") is CrisisLevel.SELF_HARM_EXPLICIT
    assert definitive_level("¿Cuándo es el parcial?") is None


def test_needs_llm_when_no_definitive_match() -> None:
    assert needs_llm("¿Cuándo es el parcial?")
    assert needs_llm("Estoy en peligro y no sé qué hacer")
    assert not needs_llm("me quiero matar")
    assert not needs_llm("Quiero morir, no aguanto más")


def test_max_crisis_level_returns_highest_level() -> None:
    assert (
        max_crisis_level(
            CrisisLevel.DISTRESS,
            CrisisLevel.SELF_HARM_AMBIGUOUS,
        )
        is CrisisLevel.SELF_HARM_AMBIGUOUS
    )
