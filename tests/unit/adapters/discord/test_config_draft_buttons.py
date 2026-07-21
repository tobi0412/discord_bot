"""Unit tests for Config draft Discord button custom_ids and view shape."""

from __future__ import annotations

from discord_bot.adapters.discord.config_draft_buttons import (
    build_config_draft_view,
    encode_config_draft_custom_id,
    parse_config_draft_custom_id,
)
from discord_bot.domain.config_update import ConfigStoreField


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
