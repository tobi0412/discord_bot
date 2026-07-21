"""Unit tests for A2 administrative-leakage boundary rules."""

from __future__ import annotations

from discord_bot.domain.tutor_admin_boundary import (
    body_leaks_administrative_content,
    strip_administrative_leakage,
)


def test_body_leaks_administrative_content_detects_parcial_fecha() -> None:
    body = (
        "Durante el curso se toman 2 parciales y hace falta asistencia. "
        "Economía viene del griego y estudia cómo se administran recursos."
    )
    assert body_leaks_administrative_content(body) is True


def test_strip_administrative_leakage_keeps_only_pedagogy() -> None:
    body = (
        "Según el reglamento se tomarán 2 parciales y hace falta asistencia mayor al 50%. "
        "Economía proviene de una palabra griega que significa administrar un hogar."
    )
    stripped = strip_administrative_leakage(body)
    assert "parcial" not in stripped.casefold()
    assert "asistencia" not in stripped.casefold()
    assert "Economía proviene" in stripped


def test_strip_administrative_leakage_leaves_clean_pedagogy_untouched() -> None:
    body = "La economía estudia cómo se administran tierra, trabajo y capital."
    assert strip_administrative_leakage(body) == body
