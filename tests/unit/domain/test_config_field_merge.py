"""Unit tests for Config dates/rules merge helpers."""

from __future__ import annotations

import pytest

from discord_bot.domain.config_field_merge import (
    ExplicitReplaceTarget,
    detect_explicit_replace_signal,
    detect_explicit_replace_targets,
    merge_named_lines,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("reemplazar reglas del curso", True),
        ("Nuevo reglamento a partir de hoy", True),
        ("reemplazar las fechas del cronograma", True),
        ("Activar TP Sistemas Multiagente. Entrega 25/07", False),
        ("Se aprueba con 7", False),
    ],
)
def test_detect_explicit_replace_signal(text: str, expected: bool) -> None:
    assert detect_explicit_replace_signal(text) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("reemplazar las fechas del cronograma", frozenset({ExplicitReplaceTarget.DATES})),
        ("reemplazar reglas del curso", frozenset({ExplicitReplaceTarget.RULES})),
        (
            "nuevo cronograma y nuevo reglamento",
            frozenset({ExplicitReplaceTarget.DATES, ExplicitReplaceTarget.RULES}),
        ),
        ("Activar TP Sistemas Multiagente", frozenset()),
    ],
)
def test_detect_explicit_replace_targets_are_field_scoped(
    text: str,
    expected: frozenset[ExplicitReplaceTarget],
) -> None:
    assert detect_explicit_replace_targets(text) == expected


def test_merge_named_lines_adds_new_milestone_without_dropping_published() -> None:
    published = "Primer parcial: 20/09\nSegundo parcial: 20/11"
    incoming = "Entrega TP Sistemas Multiagente: 25/07"

    merged = merge_named_lines(published=published, incoming=incoming)

    assert merged == (
        "Primer parcial: 20/09\nSegundo parcial: 20/11\nEntrega TP Sistemas Multiagente: 25/07"
    )


def test_merge_named_lines_updates_matching_milestone_by_name() -> None:
    published = "Primer parcial: 20/09\nSegundo parcial: 20/11"
    incoming = "Primer parcial: 25/09"

    merged = merge_named_lines(published=published, incoming=incoming)

    assert merged == "Primer parcial: 25/09\nSegundo parcial: 20/11"


def test_merge_named_lines_replace_drops_published() -> None:
    published = "Primer parcial: 20/09\nSegundo parcial: 20/11"
    incoming = "Recuperatorio: 15/12"

    merged = merge_named_lines(published=published, incoming=incoming, replace=True)

    assert merged == "Recuperatorio: 15/12"


def test_merge_named_lines_case_insensitive_name_match() -> None:
    published = "Primer Parcial: 20/09"
    incoming = "primer parcial: 01/10"

    merged = merge_named_lines(published=published, incoming=incoming)

    assert merged == "primer parcial: 01/10"
