"""Unit tests for KB label matching and anchored retrieval decisions."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.domain.config_update import ActiveEvaluable
from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.kb_label_match import (
    AmbiguousEvaluables,
    MatchedKbMaterials,
    MissingKbMaterial,
    SkipAnchoredRetrieval,
    labels_missing_from_kb,
    match_kb_materials_by_label,
    resolve_anchored_retrieval,
    should_anchor_consigna_retrieval,
)
from discord_bot.domain.models import (
    AssistanceMode,
    KbMaterialId,
    SourceVersion,
    SubjectId,
    UserId,
)

SUBJECT = SubjectId("algebra")


def _material(label: str) -> KbMaterial:
    return KbMaterial(
        material_id=KbMaterialId(f"id-{label}"),
        subject_id=SUBJECT,
        content_text="consigna",
        source_label=label,
        created_by=UserId("t1"),
        created_at=datetime(2026, 7, 8, tzinfo=UTC),
        source_version=SourceVersion("v1"),
    )


def test_match_kb_materials_by_label_case_insensitive() -> None:
    materials = (_material("TP Sistemas Multiagente"), _material("Apunte clase"))
    matched = match_kb_materials_by_label(
        materials=materials,
        label="tp sistemas multiagente",
    )
    assert matched == (_material("TP Sistemas Multiagente"),)


def test_labels_missing_from_kb() -> None:
    materials = (_material("TP A"),)
    assert labels_missing_from_kb(
        materials=materials,
        labels=("TP A", "TP B"),
    ) == ("TP B",)


def test_should_anchor_skips_solution_asks() -> None:
    assert not should_anchor_consigna_retrieval(
        message="Dame la solución completa del TP activo",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
    )
    assert should_anchor_consigna_retrieval(
        message="No entiendo la consigna del TP activo",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
    )


def test_resolve_one_evaluable_vague_question_matches_kb() -> None:
    decision = resolve_anchored_retrieval(
        message="No entiendo la consigna del TP activo",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
        active_evaluables=(ActiveEvaluable("TP Sistemas Multiagente", AssistanceMode.GUIDED_ONLY),),
        materials=(_material("TP Sistemas Multiagente"),),
    )
    assert isinstance(decision, MatchedKbMaterials)
    assert decision.label == "TP Sistemas Multiagente"


def test_resolve_missing_kb_material() -> None:
    decision = resolve_anchored_retrieval(
        message="No entiendo la consigna del TP activo",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
        active_evaluables=(ActiveEvaluable("TP Sistemas Multiagente", AssistanceMode.GUIDED_ONLY),),
        materials=(_material("task.md"),),
    )
    assert isinstance(decision, MissingKbMaterial)


def test_resolve_two_evaluables_disambiguates() -> None:
    decision = resolve_anchored_retrieval(
        message="No entiendo la consigna del TP activo",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
        active_evaluables=(
            ActiveEvaluable("TP A", AssistanceMode.GUIDED_ONLY),
            ActiveEvaluable("TP B", AssistanceMode.GUIDED_ONLY),
        ),
        materials=(_material("TP A"), _material("TP B")),
    )
    assert isinstance(decision, AmbiguousEvaluables)
    assert decision.labels == ("TP A", "TP B")


def test_resolve_theory_question_skips_anchor() -> None:
    decision = resolve_anchored_retrieval(
        message="¿Qué es ReAct?",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
        active_evaluables=(ActiveEvaluable("TP Sistemas Multiagente", AssistanceMode.GUIDED_ONLY),),
        materials=(_material("TP Sistemas Multiagente"),),
    )
    assert isinstance(decision, SkipAnchoredRetrieval)
