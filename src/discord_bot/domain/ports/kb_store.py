"""KB Store port — versioned pedagogical material partitioned by subject."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.models import (
    SubjectId,
    UserId,
)


@dataclass(frozen=True, slots=True)
class KbMaterialWritten:
    """Material stored with an adapter-assigned id and source_version."""

    material: KbMaterial


@dataclass(frozen=True, slots=True)
class KbWriteUnavailable:
    """The KB store could not run; nothing was stored."""


KbWriteResult = KbMaterialWritten | KbWriteUnavailable


class KbStore(Protocol):
    """Append-only canonical pedagogical text; obsolete versions are preserved."""

    async def add_material(
        self,
        *,
        subject_id: SubjectId,
        content_text: str,
        source_label: str | None,
        created_by: UserId,
    ) -> KbWriteResult:
        """Version new material into the subject's KB."""

    async def list_materials(self, *, subject_id: SubjectId) -> tuple[KbMaterial, ...]:
        """Return the subject's canonical materials, newest first."""
