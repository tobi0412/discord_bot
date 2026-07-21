"""A6 model instructions and deterministic teacher-facing response bodies."""

from __future__ import annotations

from typing import cast

from discord_bot.domain.config_operations import assistance_mode_ui_label
from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigStoreFieldValue,
    ConfigUpdateDraft,
    ConfigUpdateDraftFieldStatus,
    ConfigUpdateDraftNotFound,
    ConfigUpdateFieldProposal,
    ConfigUpdatePublishedField,
)
from discord_bot.domain.kb import KbMaterial

EXTRACTION_SYSTEM = (
    "Classify the teacher text into configuration operations by calling "
    "propose_config_operations. Each item in operations has kind and source_fragment.\n"
    "Kinds:\n"
    "- activar_evaluable: {kind, label, assistance_mode_floor?, source_fragment} — "
    "omit assistance_mode_floor unless the teacher names a mode explicitly "
    "(modo normal / solo pistas / sin solución).\n"
    "- desactivar_evaluable: {kind, label, source_fragment}\n"
    '- agregar_fecha: {kind, line ("Name: date"), replace_all?, source_fragment} — '
    "set replace_all only if the teacher asks to replace the whole schedule.\n"
    "- actualizar_reglas: {kind, text, replace_all?, source_fragment} — "
    "set replace_all only for explicit replace/nuevo reglamento.\n"
    "- actualizar_modalidad: {kind, text, source_fragment} — full modality block.\n"
    "source_fragment must be an exact contiguous verbatim substring of the input; "
    "never abbreviate with '...', never paraphrase, never invent dates or labels.\n"
    "Only include operations clearly supported by the text. "
    "Do not invent rules when the teacher only activates an evaluable or adds a date. "
    "When the text names an evaluable entity (TP, parcial, final, recuperatorio) with a "
    "date, emit both agregar_fecha and activar_evaluable. "
    "When the text is only a date (e.g. recuperatorio) without asking to activate "
    "restricted assistance, emit only agregar_fecha."
)

UNAVAILABLE_BODY = (
    "No pude procesar la actualización en este momento. "
    "No se guardó ningún cambio; volvé a intentarlo más tarde."
)

NO_FIELDS_BODY = (
    "No encontré cambios de configuración confirmables en el texto "
    "(fechas, reglas, modalidad o evaluables activos con cita clara). "
    "No se guardó ningún borrador."
)

KB_UNAVAILABLE_BODY = (
    "No pude incorporar el material en este momento. "
    "No se guardó nada; volvé a intentarlo más tarde."
)

EMPTY_MATERIAL_BODY = (
    "No recibí contenido para incorporar. Enviá el material pedagógico junto con el comando."
)

UNAUTHORIZED_BODY = (
    "Solo docentes o ayudantes autorizados pueden actualizar la configuración de la cátedra."
)

WRONG_SURFACE_BODY = (
    "Este comando solo funciona en el canal de material registrado para la cátedra."
)

DRAFT_NOT_FOUND_BODY = (
    "No hay un borrador pendiente para esta materia "
    "(puede haber expirado a las 24 horas). Volvé a enviar /actualizar-catedra."
)

_FIELD_UI = {
    ConfigStoreField.DATES: "Fecha nueva",
    ConfigStoreField.RULES: "Reglas",
    ConfigStoreField.MODALITY: "Modalidad",
    ConfigStoreField.ACTIVE_EVALUABLES: "Evaluable activo",
}

_FIELD_UI_SHORT = {
    ConfigStoreField.DATES: "fecha",
    ConfigStoreField.RULES: "reglas",
    ConfigStoreField.MODALITY: "modalidad",
    ConfigStoreField.ACTIVE_EVALUABLES: "evaluable activo",
}


def config_field_ui_label(field: ConfigStoreField) -> str:
    return _FIELD_UI[field]


def material_ingested_body(
    *,
    material: KbMaterial,
    suggested: bool,
    vector_indexed: bool | None = None,
) -> str:
    lines = [
        "Material incorporado a la base de conocimiento de la materia "
        f"(versión {material.source_version})."
    ]
    if material.source_label:
        lines.append(f"Fuente: {material.source_label}.")
    if vector_indexed is True:
        lines.append("Índice semántico actualizado.")
    elif vector_indexed is False:
        lines.append(
            "El material quedó guardado en KB Store, pero no pude actualizar el índice semántico."
        )
    if suggested:
        lines.append(
            "El contenido parece incluir información administrativa (fechas, reglas "
            "o modalidad). Si querés publicarla como información oficial, enviala "
            "también con /actualizar-catedra; este comando solo guarda material "
            "pedagógico."
        )
    return "\n".join(lines)


def draft_created_body(
    *,
    draft: ConfigUpdateDraft,
    proposals: tuple[ConfigUpdateFieldProposal, ...],
    missing_kb_labels: tuple[str, ...] = (),
) -> str:
    lines = ["Cambios propuestos (expiran en 24 h)", ""]
    for index, proposal in enumerate(proposals, start=1):
        lines.append(f"{index}. {config_field_ui_label(proposal.field)}")
        lines.extend(_proposal_diff_lines(proposal))
        lines.append("")

    untouched = _untouched_footer(proposals)
    if untouched:
        lines.append(untouched)
        lines.append("")

    if missing_kb_labels:
        labels = ", ".join(missing_kb_labels)
        lines.append(
            "Recordá: para que el tutoring use la consigna, incorporá el material "
            f"con /incorporar-material usando el mismo nombre ({labels})."
        )
        lines.append("")

    lines.append("Ningún cambio se publica hasta que confirmes con los botones.")
    return "\n".join(lines).rstrip() + "\n"


def confirmed_body(
    *,
    published: tuple[ConfigUpdatePublishedField, ...],
    stale: tuple[ConfigStoreField, ...],
    not_confirmable: tuple[ConfigStoreField, ...],
    pending: tuple[ConfigStoreField, ...] = (),
    published_summaries: tuple[str, ...] = (),
) -> str:
    lines: list[str] = []
    if published:
        if published_summaries:
            for summary in published_summaries:
                lines.append(f"Publicado: {summary}.")
        else:
            names = ", ".join(_FIELD_UI_SHORT[item.field] for item in published)
            lines.append(f"Publicado: {names}.")
    if pending:
        names = ", ".join(_FIELD_UI_SHORT[field] for field in pending)
        lines.append(
            f"Pendiente en el borrador: {names} (expira en 24 h). "
            "Volvé a abrir el borrador o reenviá /actualizar-catedra."
        )
    if stale:
        names = ", ".join(_FIELD_UI_SHORT[field] for field in stale)
        lines.append(
            f"No pude publicar ({names}): la configuración oficial cambió después "
            "del borrador. Generá un preview nuevo con /actualizar-catedra."
        )
    if not_confirmable:
        names = ", ".join(_FIELD_UI_SHORT[field] for field in not_confirmable)
        lines.append(f"No confirmables (no estaban pendientes en el borrador): {names}.")
    if not lines:
        lines.append("No se publicó ningún cambio.")
    return "\n".join(lines)


def writer_unavailable_body(*, published: tuple[ConfigUpdatePublishedField, ...]) -> str:
    if not published:
        return (
            "No pude publicar la configuración en este momento. "
            "No se aplicó ningún cambio; volvé a intentarlo."
        )
    names = ", ".join(_FIELD_UI_SHORT[item.field] for item in published)
    return (
        f"Se publicó {names}, pero la publicación se interrumpió. "
        "Reintentá la confirmación para los cambios restantes."
    )


def draft_not_found() -> ConfigUpdateDraftNotFound:
    return ConfigUpdateDraftNotFound(body=DRAFT_NOT_FOUND_BODY)


def published_field_summary(
    *,
    field: ConfigStoreField,
    value: ConfigStoreFieldValue,
) -> str:
    if field is ConfigStoreField.ACTIVE_EVALUABLES:
        evaluables = cast(tuple[ActiveEvaluable, ...], value)
        if not evaluables:
            return "evaluable activo — ninguno"
        parts = ", ".join(
            f"{item.label} ({assistance_mode_ui_label(item.assistance_mode_floor)})"
            for item in evaluables
        )
        return f"evaluable activo — {parts}"
    if field is ConfigStoreField.DATES:
        return f"fecha — {cast(str, value)}"
    if field is ConfigStoreField.RULES:
        return "reglas"
    if field is ConfigStoreField.MODALITY:
        return "modalidad"
    raise AssertionError(f"unhandled field: {field!r}")


def remaining_pending_fields(draft: ConfigUpdateDraft) -> tuple[ConfigStoreField, ...]:
    return tuple(
        field.field
        for field in draft.fields
        if field.status is ConfigUpdateDraftFieldStatus.PENDING
    )


def _proposal_diff_lines(proposal: ConfigUpdateFieldProposal) -> list[str]:
    if proposal.field is ConfigStoreField.ACTIVE_EVALUABLES:
        return _evaluable_diff_lines(proposal)
    if proposal.field is ConfigStoreField.MODALITY:
        return [
            f"   → {cast(str, proposal.proposed_value)}",
            f"   Actualmente: {_format_current(proposal.current_value)}",
        ]
    if proposal.field is ConfigStoreField.DATES:
        return _dates_diff_lines(proposal)
    if proposal.field is ConfigStoreField.RULES:
        return [
            f"   + {cast(str, proposal.proposed_value)}",
            f"   Actualmente: {_format_current(proposal.current_value)}",
        ]
    raise AssertionError(f"unhandled field: {proposal.field!r}")


def _evaluable_diff_lines(proposal: ConfigUpdateFieldProposal) -> list[str]:
    assert isinstance(proposal.proposed_value, tuple)
    proposed = proposal.proposed_value
    current: tuple[ActiveEvaluable, ...] = (
        proposal.current_value if isinstance(proposal.current_value, tuple) else ()
    )
    current_by_label = {item.label.casefold(): item for item in current}
    proposed_by_label = {item.label.casefold(): item for item in proposed}
    lines: list[str] = []
    for item in proposed:
        prev = current_by_label.get(item.label.casefold())
        label = f"{item.label} ({assistance_mode_ui_label(item.assistance_mode_floor)})"
        if prev is None:
            lines.append(f"   + {label}")
        elif prev.assistance_mode_floor is not item.assistance_mode_floor:
            lines.append(f"   → {label}")
    for item in current:
        if item.label.casefold() not in proposed_by_label:
            lines.append(
                f"   − {item.label} ({assistance_mode_ui_label(item.assistance_mode_floor)})"
            )
    if not lines:
        lines.append("   (sin cambios de lista)")
    lines.append(f"   Actualmente: {_format_current(current)}")
    return lines


def _dates_diff_lines(proposal: ConfigUpdateFieldProposal) -> list[str]:
    assert isinstance(proposal.proposed_value, str)
    proposed = proposal.proposed_value
    current = proposal.current_value if isinstance(proposal.current_value, str) else None
    lines = [f"   + {proposed}"]
    if current:
        lines.append(f"   Se suma a / actualiza: {current}")
    else:
        lines.append("   Actualmente: ninguna fecha publicada")
    return lines


def _format_current(value: ConfigStoreFieldValue | None) -> str:
    if value is None:
        return "ninguno"
    if isinstance(value, tuple):
        if not value:
            return "ninguno"
        return ", ".join(
            f"{item.label} ({assistance_mode_ui_label(item.assistance_mode_floor)})"
            for item in value
        )
    return value


def _untouched_footer(proposals: tuple[ConfigUpdateFieldProposal, ...]) -> str | None:
    touched = {proposal.field for proposal in proposals}
    missing: list[str] = []
    if ConfigStoreField.RULES not in touched:
        missing.append("reglas")
    if ConfigStoreField.MODALITY not in touched:
        missing.append("modalidad")
    if not missing:
        return None
    if len(missing) == 1:
        return f"No se propone cambiar {missing[0]}."
    return f"No se propone cambiar {' ni '.join(missing)}."
