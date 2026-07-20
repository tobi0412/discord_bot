"""A6 model instructions and deterministic teacher-facing response bodies."""

from __future__ import annotations

from typing import cast

from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigStoreFieldValue,
    ConfigUpdateDraft,
    ConfigUpdateDraftNotFound,
    ConfigUpdateFieldProposal,
    ConfigUpdatePublishedField,
)
from discord_bot.domain.kb import KbMaterial

EXTRACTION_SYSTEM = (
    "Extract official course configuration updates from the teacher text by calling "
    "propose_config_fields. field is one of dates, rules, modality, active_evaluables. "
    "For dates, rules, and modality, value is normalized Spanish text. "
    "For active_evaluables, value is the complete list of "
    '{"label": ..., "assistance_mode_floor": "normal|guided_only|refuse_solution"}. '
    "source_fragment must be an exact contiguous verbatim substring of the input that "
    "supports the value — copy characters as they appear, including newlines; never "
    "abbreviate with '...', never paraphrase, never invent dates or labels. "
    "Cronogramas/tablas de clases cuentan: proponé dates y, si hay parciales/"
    "recuperatorios/entregas nombrados, active_evaluables. "
    "Only include fields explicitly present in the text."
)

UNAVAILABLE_BODY = (
    "No pude procesar la actualización en este momento. "
    "No se guardó ningún cambio; volvé a intentarlo más tarde."
)

NO_FIELDS_BODY = (
    "No encontré campos de configuración confirmables en el texto "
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
    "No hay un borrador pendiente con ese identificador para esta materia "
    "(puede haber expirado a las 24 horas). Volvé a enviar /actualizar-catedra."
)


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
) -> str:
    lines = [f"Borrador de configuración {draft.draft_id} creado. Campos propuestos:"]
    for proposal in proposals:
        lines.append(
            f"- {proposal.field.value}: "
            f"{_format_value(field=proposal.field, value=proposal.proposed_value)}"
            f' (fuente: "{proposal.source_fragment}")'
        )
        if proposal.conflicts_with_current and proposal.current_value is not None:
            lines.append(
                "  ⚠ difiere del valor publicado actual: "
                f"{_format_value(field=proposal.field, value=proposal.current_value)}"
            )
    lines.append(
        "Ningún campo fue publicado. Confirmá campo por campo con el borrador "
        f"{draft.draft_id}; expira en 24 horas."
    )
    return "\n".join(lines)


def confirmed_body(
    *,
    published: tuple[ConfigUpdatePublishedField, ...],
    stale: tuple[ConfigStoreField, ...],
    not_confirmable: tuple[ConfigStoreField, ...],
) -> str:
    lines: list[str] = []
    if published:
        names = ", ".join(item.field.value for item in published)
        lines.append(f"Campos publicados en la configuración oficial: {names}.")
    if stale:
        names = ", ".join(field.value for field in stale)
        lines.append(
            f"Campos no publicados por cambios posteriores al borrador: {names}. "
            "Revisá el valor vigente y generá un borrador nuevo."
        )
    if not_confirmable:
        names = ", ".join(field.value for field in not_confirmable)
        lines.append(
            f"Campos no confirmables (no están en el borrador o ya fueron confirmados): {names}."
        )
    if not lines:
        lines.append("No se publicó ningún campo.")
    return "\n".join(lines)


def writer_unavailable_body(*, published: tuple[ConfigUpdatePublishedField, ...]) -> str:
    if not published:
        return (
            "No pude publicar la configuración en este momento. "
            "No se aplicó ningún cambio; volvé a intentarlo."
        )
    names = ", ".join(item.field.value for item in published)
    return (
        f"Se publicaron los campos {names}, pero la publicación se interrumpió. "
        "Reintentá la confirmación para los campos restantes."
    )


def draft_not_found() -> ConfigUpdateDraftNotFound:
    return ConfigUpdateDraftNotFound(body=DRAFT_NOT_FOUND_BODY)


def _format_value(*, field: ConfigStoreField, value: ConfigStoreFieldValue) -> str:
    if field is ConfigStoreField.ACTIVE_EVALUABLES:
        evaluables = cast(tuple[ActiveEvaluable, ...], value)
        if not evaluables:
            return "sin evaluables activos"
        return ", ".join(
            f"{item.label} (mínimo {item.assistance_mode_floor.value})" for item in evaluables
        )
    return cast(str, value)
