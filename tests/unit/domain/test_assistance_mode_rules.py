"""Unit tests for assistance-mode pure rules."""

from __future__ import annotations

from discord_bot.domain.assistance_mode_rules import (
    draft_violates_assistance_mode,
    max_assistance_mode,
    solution_request_bump,
)
from discord_bot.domain.models import AssistanceMode


def test_max_assistance_mode_returns_strictest_mode() -> None:
    assert max_assistance_mode(AssistanceMode.NORMAL, AssistanceMode.GUIDED_ONLY) is (
        AssistanceMode.GUIDED_ONLY
    )
    assert (
        max_assistance_mode(
            AssistanceMode.GUIDED_ONLY,
            AssistanceMode.REFUSE_SOLUTION,
        )
        is AssistanceMode.REFUSE_SOLUTION
    )


def test_solution_request_bump_detects_complete_solution_asks() -> None:
    assert solution_request_bump("dame la solución completa") is AssistanceMode.REFUSE_SOLUTION
    assert solution_request_bump("¿Cómo empiezo?") is AssistanceMode.NORMAL


def test_draft_violates_assistance_mode_blocks_complete_solution_drafts() -> None:
    body = "Acá está la solución completa: derivá, igualá a cero y entregá x=2."
    assert draft_violates_assistance_mode(
        body=body,
        assistance_mode=AssistanceMode.GUIDED_ONLY,
    )
    assert not draft_violates_assistance_mode(
        body=body,
        assistance_mode=AssistanceMode.NORMAL,
    )
