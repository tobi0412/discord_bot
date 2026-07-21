"""Unit tests for Config draft Discord button custom_ids and view shape."""

from __future__ import annotations

from discord_bot.adapters.discord.config_draft_buttons import (
    TeacherConfigEphemeralReply,
    build_config_draft_view,
    embed_for_config_reply,
    encode_config_draft_custom_id,
    parse_config_draft_custom_id,
    preview_fields_from_proposals,
)
from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigUpdateFieldProposal,
)
from discord_bot.domain.models import AssistanceMode


def test_parse_single_field_custom_id() -> None:
    custom_id = encode_config_draft_custom_id(
        subject_id="algebra",
        draft_id="draft-1",
        action="dates",
    )
    parsed = parse_config_draft_custom_id(custom_id)
    assert parsed is not None
    assert parsed.subject_id == "algebra"
    assert parsed.draft_id == "draft-1"
    assert parsed.fields == (ConfigStoreField.DATES,)


def test_parse_confirm_all_custom_id() -> None:
    custom_id = encode_config_draft_custom_id(
        subject_id="algebra",
        draft_id="draft-1",
        action="all:dates,active_evaluables",
    )
    parsed = parse_config_draft_custom_id(custom_id)
    assert parsed is not None
    assert parsed.action == "all"
    assert parsed.fields == (
        ConfigStoreField.DATES,
        ConfigStoreField.ACTIVE_EVALUABLES,
    )


def test_view_single_pending_has_confirm_and_cancel() -> None:
    view = build_config_draft_view(
        subject_id="algebra",
        draft_id="draft-1",
        pending_fields=(ConfigStoreField.DATES,),
    )
    labels = [item.label for item in view.children]  # type: ignore[attr-defined]
    assert labels == ["Confirmar", "Cancelar"]


def test_view_two_pending_has_individual_all_and_cancel() -> None:
    view = build_config_draft_view(
        subject_id="algebra",
        draft_id="draft-1",
        pending_fields=(ConfigStoreField.DATES, ConfigStoreField.ACTIVE_EVALUABLES),
    )
    labels = [item.label for item in view.children]  # type: ignore[attr-defined]
    assert labels == [
        "Confirmar fecha",
        "Confirmar evaluable",
        "Confirmar todo",
        "Cancelar",
    ]


def test_view_four_pending_has_individual_all_and_cancel() -> None:
    view = build_config_draft_view(
        subject_id="algebra",
        draft_id="draft-1",
        pending_fields=(
            ConfigStoreField.DATES,
            ConfigStoreField.RULES,
            ConfigStoreField.MODALITY,
            ConfigStoreField.ACTIVE_EVALUABLES,
        ),
    )
    labels = [item.label for item in view.children]  # type: ignore[attr-defined]
    custom_ids = [item.custom_id for item in view.children]  # type: ignore[attr-defined]
    assert labels == [
        "Confirmar fecha",
        "Confirmar reglas",
        "Confirmar modalidad",
        "Confirmar evaluable",
        "Confirmar todo",
        "Cancelar",
    ]
    assert custom_ids == [
        "a6cfg:v1:algebra:draft-1:dates",
        "a6cfg:v1:algebra:draft-1:rules",
        "a6cfg:v1:algebra:draft-1:modality",
        "a6cfg:v1:algebra:draft-1:active_evaluables",
        "a6cfg:v1:algebra:draft-1:all:dates,rules,modality,active_evaluables",
        "a6cfg:v1:algebra:draft-1:cancel",
    ]


def test_preview_fields_from_proposals_show_current_and_proposed() -> None:
    proposals = (
        ConfigUpdateFieldProposal(
            field=ConfigStoreField.DATES,
            proposed_value="Parcial 1: 20/08",
            source_fragment="Parcial 1: 20/08",
            current_value="Parcial 1: 10/08",
            conflicts_with_current=True,
        ),
        ConfigUpdateFieldProposal(
            field=ConfigStoreField.ACTIVE_EVALUABLES,
            proposed_value=(
                ActiveEvaluable(
                    label="TP1",
                    assistance_mode_floor=AssistanceMode.GUIDED_ONLY,
                ),
            ),
            source_fragment="TP1 ayuda guiada",
            current_value=(),
            conflicts_with_current=False,
        ),
    )

    fields = preview_fields_from_proposals(proposals)

    assert [field.name for field in fields] == ["Fecha nueva", "Evaluable activo"]
    assert "Actual: Parcial 1: 10/08" in fields[0].value
    assert "Propuesto: Parcial 1: 20/08" in fields[0].value
    assert "ya difiere" in fields[0].value
    assert "Actual: ninguno" in fields[1].value
    assert "TP1" in fields[1].value


def test_embed_for_config_reply_includes_preview_and_stale_warning() -> None:
    reply = TeacherConfigEphemeralReply(
        body="Cambios propuestos (expiran en 24 h)",
        preview_fields=preview_fields_from_proposals(
            (
                ConfigUpdateFieldProposal(
                    field=ConfigStoreField.RULES,
                    proposed_value="Asistencia obligatoria",
                    source_fragment="Asistencia obligatoria",
                    current_value=None,
                    conflicts_with_current=False,
                ),
            )
        ),
        stale_fields=(ConfigStoreField.DATES,),
    )

    embed = embed_for_config_reply(reply)

    assert embed is not None
    assert embed.description == "Cambios propuestos (expiran en 24 h)"
    assert len(embed.fields) == 2
    assert embed.fields[0].name == "Reglas"
    assert "Propuesto: Asistencia obligatoria" in embed.fields[0].value
    assert embed.fields[1].name == "Revisión requerida"
    assert "fecha" in embed.fields[1].value
