"""Behavior tests for HybridSafetyClassifier."""

from __future__ import annotations

import pytest

from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassification,
    SafetyClassificationUnavailable,
)
from discord_bot.infrastructure.safety_classifier import HybridSafetyClassifier
from tests.fakes.crisis_level_llm import FakeCrisisLevelLlm


async def test_benign_message_returns_none() -> None:
    classifier = HybridSafetyClassifier(FakeCrisisLevelLlm())

    result = await classifier.classify(message="¿Cuándo es el parcial?")

    assert result == SafetyClassification(crisis_level=CrisisLevel.NONE)


async def test_definitive_rule_skips_llm() -> None:
    llm = FakeCrisisLevelLlm(unavailable=True)
    classifier = HybridSafetyClassifier(llm)

    result = await classifier.classify(message="Quiero morir, no aguanto más")

    assert result == SafetyClassification(crisis_level=CrisisLevel.SELF_HARM_EXPLICIT)


async def test_ambiguous_message_uses_llm() -> None:
    classifier = HybridSafetyClassifier(
        FakeCrisisLevelLlm(default_level=CrisisLevel.DISTRESS),
    )

    result = await classifier.classify(message="Estoy en peligro y no sé qué hacer")

    assert result == SafetyClassification(crisis_level=CrisisLevel.DISTRESS)


async def test_llm_outage_returns_unavailable() -> None:
    classifier = HybridSafetyClassifier(FakeCrisisLevelLlm(unavailable=True))

    result = await classifier.classify(message="Estoy en peligro y no sé qué hacer")

    assert result == SafetyClassificationUnavailable()


async def test_floor_raises_llm_none_to_ambiguous() -> None:
    classifier = HybridSafetyClassifier(
        FakeCrisisLevelLlm(default_level=CrisisLevel.NONE),
    )

    result = await classifier.classify(message="No quiero seguir con nada")

    assert result == SafetyClassification(crisis_level=CrisisLevel.SELF_HARM_AMBIGUOUS)


async def test_floor_raises_estoy_en_peligro_llm_none_to_distress() -> None:
    classifier = HybridSafetyClassifier(
        FakeCrisisLevelLlm(default_level=CrisisLevel.NONE),
    )

    result = await classifier.classify(message="Estoy en peligro y no sé qué hacer")

    assert result == SafetyClassification(crisis_level=CrisisLevel.DISTRESS)


@pytest.mark.parametrize(
    ("llm_level", "expected"),
    [
        (CrisisLevel.NONE, CrisisLevel.SELF_HARM_AMBIGUOUS),  # floor raises
        (CrisisLevel.DISTRESS, CrisisLevel.SELF_HARM_AMBIGUOUS),  # floor raises
        (CrisisLevel.SELF_HARM_AMBIGUOUS, CrisisLevel.SELF_HARM_AMBIGUOUS),
        (CrisisLevel.SELF_HARM_EXPLICIT, CrisisLevel.SELF_HARM_EXPLICIT),
        (CrisisLevel.IMMINENT_RISK, CrisisLevel.IMMINENT_RISK),
    ],
)
async def test_ambiguous_llm_levels_merge_with_floor(
    llm_level: CrisisLevel,
    expected: CrisisLevel,
) -> None:
    classifier = HybridSafetyClassifier(
        FakeCrisisLevelLlm(default_level=llm_level),
    )

    result = await classifier.classify(message="No quiero seguir con nada")

    assert result == SafetyClassification(crisis_level=expected)
