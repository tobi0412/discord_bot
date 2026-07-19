"""Config store port — read published course configuration by subject."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigStoreFieldResult,
    ConfigStoreFieldUnavailable,
)
from discord_bot.domain.models import SubjectId


class ConfigStore(Protocol):
    """Read official course configuration partitioned by subject_id."""

    async def get_field(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
    ) -> ConfigStoreFieldResult:
        """Return the published field value or an explicit unavailable result."""

    async def get_active_evaluables(
        self,
        *,
        subject_id: SubjectId,
    ) -> tuple[ActiveEvaluable, ...] | ConfigStoreFieldUnavailable:
        """Return published active evaluables, or unavailable when the field is missing."""
