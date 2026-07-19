"""Map Config Store domain values to and from config_store_fields.value_text."""

from __future__ import annotations

import json

from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigStoreFieldValue,
)
from discord_bot.domain.models import AssistanceMode


def _active_evaluables_to_row_text(value: ConfigStoreFieldValue) -> str:
    if not isinstance(value, tuple):
        msg = "active_evaluables requires a tuple of ActiveEvaluable"
        raise TypeError(msg)
    payload = [
        {
            "label": evaluable.label,
            "assistance_mode_floor": evaluable.assistance_mode_floor.value,
        }
        for evaluable in value
    ]
    return json.dumps(payload, separators=(",", ":"))


def _active_evaluables_from_row_text(value_text: str) -> tuple[ActiveEvaluable, ...]:
    raw = json.loads(value_text)
    if not isinstance(raw, list):
        msg = "active_evaluables payload must be a JSON array"
        raise TypeError(msg)
    return tuple(
        ActiveEvaluable(
            label=item["label"],
            assistance_mode_floor=AssistanceMode(item["assistance_mode_floor"]),
        )
        for item in raw
    )


def map_config_store_value_to_row_text(
    field: ConfigStoreField,
    value: ConfigStoreFieldValue,
) -> str:
    """Map a domain value into the value_text column for config_store_fields."""
    match field:
        case ConfigStoreField.ACTIVE_EVALUABLES:
            return _active_evaluables_to_row_text(value)
        case _:
            if not isinstance(value, str):
                msg = f"{field.value} requires a string value"
                raise TypeError(msg)
            return value


def map_row_text_to_config_store_value(
    field: ConfigStoreField,
    value_text: str,
) -> ConfigStoreFieldValue:
    """Map value_text from config_store_fields into the domain value for field."""
    match field:
        case ConfigStoreField.ACTIVE_EVALUABLES:
            return _active_evaluables_from_row_text(value_text)
        case _:
            return value_text
