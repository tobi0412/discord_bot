"""Unit tests for Config operation apply / floor defaults."""

from __future__ import annotations

import pytest

from discord_bot.domain.config_operations import (
    ActivarEvaluableOp,
    ActualizarModalidadOp,
    ActualizarReglasOp,
    AgregarFechaOp,
    DesactivarEvaluableOp,
    activate_evaluable,
    apply_operations_to_published,
    assistance_mode_ui_label,
    deactivate_evaluable,
    default_assistance_mode_floor,
    parse_assistance_mode_override,
)
from discord_bot.domain.config_update import ActiveEvaluable, ConfigStoreField
from discord_bot.domain.models import AssistanceMode


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("TP Sistemas Multiagente", AssistanceMode.GUIDED_ONLY),
        ("Trabajo práctico 1", AssistanceMode.GUIDED_ONLY),
        ("Parcial 1", AssistanceMode.REFUSE_SOLUTION),
        ("Final", AssistanceMode.REFUSE_SOLUTION),
        ("Recuperatorio", AssistanceMode.REFUSE_SOLUTION),
        ("Quiz sorpresa", AssistanceMode.GUIDED_ONLY),
    ],
)
def test_default_assistance_mode_floor(label: str, expected: AssistanceMode) -> None:
    assert default_assistance_mode_floor(label) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("TP en modo normal", AssistanceMode.NORMAL),
        ("solo pistas para este TP", AssistanceMode.GUIDED_ONLY),
        ("sin solución lista", AssistanceMode.REFUSE_SOLUTION),
        ("Activar TP Sistemas Multiagente", None),
    ],
)
def test_parse_assistance_mode_override(
    text: str,
    expected: AssistanceMode | None,
) -> None:
    assert parse_assistance_mode_override(text) is expected


@pytest.mark.parametrize(
    ("mode", "label"),
    [
        (AssistanceMode.GUIDED_ONLY, "ayuda guiada"),
        (AssistanceMode.REFUSE_SOLUTION, "sin solución lista"),
        (AssistanceMode.NORMAL, "modo normal"),
    ],
)
def test_assistance_mode_ui_label(mode: AssistanceMode, label: str) -> None:
    assert assistance_mode_ui_label(mode) == label


def test_activate_evaluable_preserves_others_and_updates_same_label() -> None:
    published = (
        ActiveEvaluable("TP A", AssistanceMode.GUIDED_ONLY),
        ActiveEvaluable("Parcial 1", AssistanceMode.REFUSE_SOLUTION),
    )

    activated = activate_evaluable(
        published,
        ActiveEvaluable("TP A", AssistanceMode.NORMAL),
    )
    added = activate_evaluable(
        published,
        ActiveEvaluable("TP B", AssistanceMode.GUIDED_ONLY),
    )

    assert activated == (
        ActiveEvaluable("TP A", AssistanceMode.NORMAL),
        ActiveEvaluable("Parcial 1", AssistanceMode.REFUSE_SOLUTION),
    )
    assert added == (
        ActiveEvaluable("TP A", AssistanceMode.GUIDED_ONLY),
        ActiveEvaluable("Parcial 1", AssistanceMode.REFUSE_SOLUTION),
        ActiveEvaluable("TP B", AssistanceMode.GUIDED_ONLY),
    )


def test_deactivate_evaluable_removes_by_label_case_insensitive() -> None:
    published = (
        ActiveEvaluable("TP A", AssistanceMode.GUIDED_ONLY),
        ActiveEvaluable("TP B", AssistanceMode.GUIDED_ONLY),
    )

    assert deactivate_evaluable(published, "tp a") == (
        ActiveEvaluable("TP B", AssistanceMode.GUIDED_ONLY),
    )


def test_apply_ops_activar_tp_with_fecha_does_not_touch_rules() -> None:
    """Escenario 1 + 4: activar TP + fecha; rules/modality intactos (no propuestos)."""

    published = {
        ConfigStoreField.DATES: "Primer parcial: 20/09\nSegundo parcial: 20/11",
        ConfigStoreField.RULES: "Se aprueba con 4",
        ConfigStoreField.MODALITY: "Presencial",
        ConfigStoreField.ACTIVE_EVALUABLES: (),
    }
    ops = (
        ActivarEvaluableOp(
            label="TP Sistemas Multiagente",
            source_fragment="Activar TP Sistemas Multiagente",
        ),
        AgregarFechaOp(
            line="Entrega TP Sistemas Multiagente: 25/07",
            source_fragment="Entrega 25/07",
        ),
    )

    proposals = apply_operations_to_published(
        operations=ops,
        published=published,
        teacher_text="Activar TP Sistemas Multiagente. Entrega 25/07",
    )

    fields = {p.field for p in proposals}
    assert fields == {ConfigStoreField.DATES, ConfigStoreField.ACTIVE_EVALUABLES}
    dates = next(p for p in proposals if p.field is ConfigStoreField.DATES)
    evaluables = next(p for p in proposals if p.field is ConfigStoreField.ACTIVE_EVALUABLES)
    assert dates.proposed_value == (
        "Primer parcial: 20/09\nSegundo parcial: 20/11\nEntrega TP Sistemas Multiagente: 25/07"
    )
    assert evaluables.proposed_value == (
        ActiveEvaluable("TP Sistemas Multiagente", AssistanceMode.GUIDED_ONLY),
    )


def test_apply_ops_solo_fecha_recuperatorio() -> None:
    """Escenario 2: solo fecha; sin bloque evaluable."""

    proposals = apply_operations_to_published(
        operations=(
            AgregarFechaOp(
                line="Recuperatorio: 15/12",
                source_fragment="Recuperatorio 15/12",
            ),
        ),
        published={ConfigStoreField.DATES: "Primer parcial: 20/09"},
        teacher_text="Recuperatorio 15/12",
    )

    assert len(proposals) == 1
    assert proposals[0].field is ConfigStoreField.DATES
    assert proposals[0].proposed_value == ("Primer parcial: 20/09\nRecuperatorio: 15/12")


def test_apply_ops_parcial_fecha_and_evaluable_with_refuse_floor() -> None:
    """Escenario 3: parcial → fecha merge + evaluable refuse_solution."""

    proposals = apply_operations_to_published(
        operations=(
            AgregarFechaOp(line="Parcial 1: 20/09", source_fragment="Parcial 1 el 20/09"),
            ActivarEvaluableOp(label="Parcial 1", source_fragment="Parcial 1 el 20/09"),
        ),
        published={ConfigStoreField.DATES: None, ConfigStoreField.ACTIVE_EVALUABLES: ()},
        teacher_text="Parcial 1 el 20/09",
    )

    by_field = {p.field: p.proposed_value for p in proposals}
    assert by_field[ConfigStoreField.DATES] == "Parcial 1: 20/09"
    assert by_field[ConfigStoreField.ACTIVE_EVALUABLES] == (
        ActiveEvaluable("Parcial 1", AssistanceMode.REFUSE_SOLUTION),
    )


def test_apply_ops_rules_merge_preserves_published_unless_explicit_replace() -> None:
    published = {ConfigStoreField.RULES: "Asistencia: 75%"}
    merge_proposals = apply_operations_to_published(
        operations=(
            ActualizarReglasOp(text="Se aprueba con 7", source_fragment="Se aprueba con 7"),
        ),
        published=published,
        teacher_text="Se aprueba con 7",
    )
    replace_proposals = apply_operations_to_published(
        operations=(
            ActualizarReglasOp(
                text="Se aprueba con 7",
                replace_all=True,
                source_fragment="nuevo reglamento",
            ),
        ),
        published=published,
        teacher_text="reemplazar reglas. Se aprueba con 7",
    )

    assert merge_proposals[0].proposed_value == "Asistencia: 75%\nSe aprueba con 7"
    assert replace_proposals[0].proposed_value == "Se aprueba con 7"


def test_apply_ops_modality_replaces() -> None:
    proposals = apply_operations_to_published(
        operations=(ActualizarModalidadOp(text="Virtual sincrónica", source_fragment="Virtual"),),
        published={ConfigStoreField.MODALITY: "Presencial"},
    )

    assert proposals[0].field is ConfigStoreField.MODALITY
    assert proposals[0].proposed_value == "Virtual sincrónica"


def test_apply_ops_desactivar_evaluable() -> None:
    proposals = apply_operations_to_published(
        operations=(DesactivarEvaluableOp(label="TP A", source_fragment="Cerrar TP A"),),
        published={
            ConfigStoreField.ACTIVE_EVALUABLES: (
                ActiveEvaluable("TP A", AssistanceMode.GUIDED_ONLY),
                ActiveEvaluable("TP B", AssistanceMode.GUIDED_ONLY),
            )
        },
    )

    assert proposals[0].proposed_value == (ActiveEvaluable("TP B", AssistanceMode.GUIDED_ONLY),)


def test_mode_override_does_not_bleed_across_activar_ops() -> None:
    proposals = apply_operations_to_published(
        operations=(
            ActivarEvaluableOp(
                label="TP Sistemas Multiagente",
                source_fragment="TP en modo normal",
            ),
            ActivarEvaluableOp(
                label="Parcial 1",
                source_fragment="Parcial 1 en curso",
            ),
        ),
        published={ConfigStoreField.ACTIVE_EVALUABLES: ()},
        teacher_text="TP en modo normal. Parcial 1 en curso.",
    )

    evaluables = proposals[0].proposed_value
    assert isinstance(evaluables, tuple)
    by_label = {item.label: item.assistance_mode_floor for item in evaluables}
    assert by_label["TP Sistemas Multiagente"] is AssistanceMode.NORMAL
    assert by_label["Parcial 1"] is AssistanceMode.REFUSE_SOLUTION


def test_dates_replace_signal_does_not_wipe_rules() -> None:
    proposals = apply_operations_to_published(
        operations=(
            AgregarFechaOp(
                line="Recuperatorio: 15/12",
                source_fragment="reemplazar las fechas",
            ),
            ActualizarReglasOp(
                text="Se aprueba con 7",
                source_fragment="Se aprueba con 7",
            ),
        ),
        published={
            ConfigStoreField.DATES: "Primer parcial: 20/09",
            ConfigStoreField.RULES: "Asistencia: 75%",
        },
        teacher_text="reemplazar las fechas. Recuperatorio 15/12. Se aprueba con 7",
    )

    by_field = {p.field: p.proposed_value for p in proposals}
    assert by_field[ConfigStoreField.DATES] == "Recuperatorio: 15/12"
    assert by_field[ConfigStoreField.RULES] == "Asistencia: 75%\nSe aprueba con 7"
