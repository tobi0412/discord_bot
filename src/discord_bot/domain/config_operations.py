"""Typed Config update operations and deterministic apply against published values."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from discord_bot.domain.config_field_merge import (
    ExplicitReplaceTarget,
    detect_explicit_replace_targets,
    merge_named_lines,
)
from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigStoreFieldValue,
)
from discord_bot.domain.models import AssistanceMode

_TP_LABEL = re.compile(
    r"(?i)\b(?:tp|t\.?\s*p\.?|trabajo\s+pr[aá]ctico)\b",
)
_EXAM_LABEL = re.compile(
    r"(?i)\b(?:parcial|final|recuperatorio)\b",
)
_MODE_NORMAL = re.compile(r"(?i)\bmodo\s+normal\b")
_MODE_GUIDED = re.compile(r"(?i)\b(?:solo\s+pistas|ayuda\s+guiada|modo\s+guiado)\b")
_MODE_REFUSE = re.compile(
    r"(?i)\b(?:sin\s+soluci[oó]n(?:\s+lista|\s+completa)?|modo\s+sin\s+soluci[oó]n)\b",
)


class ConfigOperationKind(StrEnum):
    ACTIVAR_EVALUABLE = "activar_evaluable"
    DESACTIVAR_EVALUABLE = "desactivar_evaluable"
    AGREGAR_FECHA = "agregar_fecha"
    ACTUALIZAR_REGLAS = "actualizar_reglas"
    ACTUALIZAR_MODALIDAD = "actualizar_modalidad"


@dataclass(frozen=True, slots=True)
class ActivarEvaluableOp:
    kind: ConfigOperationKind = ConfigOperationKind.ACTIVAR_EVALUABLE
    label: str = ""
    assistance_mode_floor: AssistanceMode | None = None
    source_fragment: str = ""


@dataclass(frozen=True, slots=True)
class DesactivarEvaluableOp:
    kind: ConfigOperationKind = ConfigOperationKind.DESACTIVAR_EVALUABLE
    label: str = ""
    source_fragment: str = ""


@dataclass(frozen=True, slots=True)
class AgregarFechaOp:
    kind: ConfigOperationKind = ConfigOperationKind.AGREGAR_FECHA
    line: str = ""
    replace_all: bool = False
    source_fragment: str = ""


@dataclass(frozen=True, slots=True)
class ActualizarReglasOp:
    kind: ConfigOperationKind = ConfigOperationKind.ACTUALIZAR_REGLAS
    text: str = ""
    replace_all: bool = False
    source_fragment: str = ""


@dataclass(frozen=True, slots=True)
class ActualizarModalidadOp:
    kind: ConfigOperationKind = ConfigOperationKind.ACTUALIZAR_MODALIDAD
    text: str = ""
    source_fragment: str = ""


ConfigOperation = (
    ActivarEvaluableOp
    | DesactivarEvaluableOp
    | AgregarFechaOp
    | ActualizarReglasOp
    | ActualizarModalidadOp
)


@dataclass(frozen=True, slots=True)
class FieldProposalBuild:
    """One Config field ready to enter an A6 confirmation draft."""

    field: ConfigStoreField
    proposed_value: ConfigStoreFieldValue
    source_fragment: str


def default_assistance_mode_floor(label: str) -> AssistanceMode:
    """Defaults by inferred evaluable type; TP → guided, exam → refuse."""

    if _EXAM_LABEL.search(label) and not _TP_LABEL.search(label):
        return AssistanceMode.REFUSE_SOLUTION
    return AssistanceMode.GUIDED_ONLY


def parse_assistance_mode_override(text: str) -> AssistanceMode | None:
    """Optional textual override; last matching cue wins when several appear."""

    matches: list[tuple[int, AssistanceMode]] = []
    for pattern, mode in (
        (_MODE_NORMAL, AssistanceMode.NORMAL),
        (_MODE_GUIDED, AssistanceMode.GUIDED_ONLY),
        (_MODE_REFUSE, AssistanceMode.REFUSE_SOLUTION),
    ):
        for match in pattern.finditer(text):
            matches.append((match.start(), mode))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0])
    return matches[-1][1]


def assistance_mode_ui_label(mode: AssistanceMode) -> str:
    """Spanish UI copy for assistance floors (no internal enum names)."""

    match mode:
        case AssistanceMode.NORMAL:
            return "modo normal"
        case AssistanceMode.GUIDED_ONLY:
            return "ayuda guiada"
        case AssistanceMode.REFUSE_SOLUTION:
            return "sin solución lista"
        case _:
            raise AssertionError(f"unhandled assistance mode: {mode!r}")


def activate_evaluable(
    published: tuple[ActiveEvaluable, ...],
    item: ActiveEvaluable,
) -> tuple[ActiveEvaluable, ...]:
    """Copy published list and add/update one label (complete-list semantics)."""

    needle = item.label.casefold()
    out: list[ActiveEvaluable] = []
    replaced = False
    for existing in published:
        if existing.label.casefold() == needle:
            out.append(
                ActiveEvaluable(
                    label=item.label,
                    assistance_mode_floor=item.assistance_mode_floor,
                )
            )
            replaced = True
        else:
            out.append(existing)
    if not replaced:
        out.append(item)
    return tuple(out)


def deactivate_evaluable(
    published: tuple[ActiveEvaluable, ...],
    label: str,
) -> tuple[ActiveEvaluable, ...]:
    """Copy published list minus the named label (case-insensitive)."""

    return tuple(item for item in published if item.label.casefold() != label.casefold())


def apply_operations_to_published(
    *,
    operations: tuple[ConfigOperation, ...],
    published: dict[ConfigStoreField, ConfigStoreFieldValue | None],
    teacher_text: str = "",
) -> tuple[FieldProposalBuild, ...]:
    """Resolve operations against published Config into field-level proposals.

    Only fields touched by at least one operation appear in the result.
    Multiple ops on the same field compose in order.
    """

    replace_targets = detect_explicit_replace_targets(teacher_text)
    proposals: list[FieldProposalBuild] = []

    date_ops = tuple(op for op in operations if isinstance(op, AgregarFechaOp))
    if date_ops:
        value, fragment = _apply_named_merge_ops(
            items=tuple((op.line, op.replace_all, op.source_fragment) for op in date_ops),
            published=_as_str(published.get(ConfigStoreField.DATES)),
            explicit_replace=ExplicitReplaceTarget.DATES in replace_targets,
        )
        proposals.append(
            FieldProposalBuild(
                field=ConfigStoreField.DATES,
                proposed_value=value,
                source_fragment=fragment,
            )
        )

    rules_ops = tuple(op for op in operations if isinstance(op, ActualizarReglasOp))
    if rules_ops:
        value, fragment = _apply_named_merge_ops(
            items=tuple((op.text, op.replace_all, op.source_fragment) for op in rules_ops),
            published=_as_str(published.get(ConfigStoreField.RULES)),
            explicit_replace=ExplicitReplaceTarget.RULES in replace_targets,
        )
        proposals.append(
            FieldProposalBuild(
                field=ConfigStoreField.RULES,
                proposed_value=value,
                source_fragment=fragment,
            )
        )

    modality_ops = tuple(op for op in operations if isinstance(op, ActualizarModalidadOp))
    if modality_ops:
        last = modality_ops[-1]
        proposals.append(
            FieldProposalBuild(
                field=ConfigStoreField.MODALITY,
                proposed_value=last.text.strip(),
                source_fragment=last.source_fragment or last.text.strip(),
            )
        )

    evaluable_ops = tuple(
        op for op in operations if isinstance(op, (ActivarEvaluableOp, DesactivarEvaluableOp))
    )
    if evaluable_ops:
        evaluables_value, evaluables_fragment = _apply_evaluable_ops(
            evaluable_ops,
            published_evaluables=_as_evaluables(published.get(ConfigStoreField.ACTIVE_EVALUABLES)),
            teacher_text=teacher_text,
        )
        proposals.append(
            FieldProposalBuild(
                field=ConfigStoreField.ACTIVE_EVALUABLES,
                proposed_value=evaluables_value,
                source_fragment=evaluables_fragment,
            )
        )

    return tuple(proposals)


def _apply_named_merge_ops(
    *,
    items: tuple[tuple[str, bool, str], ...],
    published: str | None,
    explicit_replace: bool,
) -> tuple[str, str]:
    """Apply ordered (incoming, replace_all, source_fragment) merges for dates/rules."""

    value = published
    fragments: list[str] = []
    for index, (incoming, replace_all, source_fragment) in enumerate(items):
        replace = replace_all or (explicit_replace and index == 0)
        value = merge_named_lines(
            published=None if replace else value,
            incoming=incoming,
            replace=replace,
        )
        if source_fragment:
            fragments.append(source_fragment)
    return (value or "").strip(), "\n".join(fragments) if fragments else (value or "")


def _apply_evaluable_ops(
    operations: tuple[ActivarEvaluableOp | DesactivarEvaluableOp, ...],
    *,
    published_evaluables: tuple[ActiveEvaluable, ...],
    teacher_text: str,
) -> tuple[tuple[ActiveEvaluable, ...], str]:
    evaluables = published_evaluables
    fragments: list[str] = []
    activar_ops = tuple(op for op in operations if isinstance(op, ActivarEvaluableOp))
    sole_activar = len(activar_ops) == 1
    for op in operations:
        if isinstance(op, ActivarEvaluableOp):
            floor = _floor_for_activar(
                op,
                teacher_text=teacher_text,
                sole_activar=sole_activar,
            )
            evaluables = activate_evaluable(
                evaluables,
                ActiveEvaluable(label=op.label.strip(), assistance_mode_floor=floor),
            )
        else:
            evaluables = deactivate_evaluable(evaluables, op.label.strip())
        if op.source_fragment:
            fragments.append(op.source_fragment)
    return evaluables, "\n".join(fragments) if fragments else ""


def _floor_for_activar(
    op: ActivarEvaluableOp,
    *,
    teacher_text: str,
    sole_activar: bool,
) -> AssistanceMode:
    """Resolve floor without letting one TP mode cue bleed onto other evaluables."""

    if op.assistance_mode_floor is not None:
        return op.assistance_mode_floor
    scoped = parse_assistance_mode_override(op.source_fragment)
    if scoped is not None:
        return scoped
    if sole_activar:
        global_override = parse_assistance_mode_override(teacher_text)
        if global_override is not None:
            return global_override
    return default_assistance_mode_floor(op.label)


def _as_str(value: ConfigStoreFieldValue | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return None


def _as_evaluables(
    value: ConfigStoreFieldValue | None,
) -> tuple[ActiveEvaluable, ...]:
    if value is None:
        return ()
    if isinstance(value, tuple):
        return value
    return ()
