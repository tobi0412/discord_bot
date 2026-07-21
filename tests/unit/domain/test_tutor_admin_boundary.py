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


def test_strip_mixed_turn_admin_hint_keeps_only_pedagogy() -> None:
    """A2 sees the full mixed message and must not publish deadline/where-to-look hints."""
    body = (
        "Tu pregunta tiene dos partes: (1) “¿cuándo es el TP?” y (2) patrones.\n\n"
        "1) Sobre “¿cuándo es el TP?”\n"
        "Pista: buscá en el aula virtual o en el cronograma.\n\n"
        "2) Patrones para diseñar un agente\n"
        "En el apunte se listan piezas típicas de sistemas agentic."
    )
    stripped = strip_administrative_leakage(body)
    assert "dos partes" not in stripped.casefold()
    assert "cuándo es" not in stripped.casefold()
    assert "aula virtual" not in stripped.casefold()
    assert "cronograma" not in stripped.casefold()
    assert "Patrones para diseñar un agente" in stripped
    assert "sistemas agentic" in stripped
