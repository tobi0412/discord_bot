"""Config Store writer port — versioned publication of confirmed fields."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigStoreFieldValue,
)
from discord_bot.domain.models import (
    SourceVersion,
    SubjectId,
)


@dataclass(frozen=True, slots=True)
class ConfigStoreFieldPublished:
    """Field published; the new opaque source_version was assigned on write."""

    source_version: SourceVersion

    def published_version(self) -> SourceVersion | None:
        return self.source_version


@dataclass(frozen=True, slots=True)
class ConfigStoreWriteUnavailable:
    """The writer could not run; the field remains unpublished."""

    def published_version(self) -> SourceVersion | None:
        return None


ConfigStoreWriteResult = ConfigStoreFieldPublished | ConfigStoreWriteUnavailable


class ConfigStoreWriter(Protocol):
    """Publish one confirmed field, preserving the replaced value in history."""

    async def publish_field(
        self,
        *,
        subject_id: SubjectId,
        field: ConfigStoreField,
        value: ConfigStoreFieldValue,
    ) -> ConfigStoreWriteResult:
        """Replace the published value for the field and record version history."""
