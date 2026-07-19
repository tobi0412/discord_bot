"""In-memory KbStore fake for tests."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.models import (
    KbMaterialId,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.kb_store import (
    KbMaterialWritten,
    KbWriteResult,
    KbWriteUnavailable,
)


class FakeKbStore:
    """Append-only KB material storage partitioned by subject_id."""

    def __init__(self, *, unavailable: bool = False) -> None:
        self._unavailable = unavailable
        self._counter = 0
        self.materials: list[KbMaterial] = []

    async def add_material(
        self,
        *,
        subject_id: SubjectId,
        content_text: str,
        source_label: str | None,
        created_by: UserId,
    ) -> KbWriteResult:
        if self._unavailable:
            return KbWriteUnavailable()
        self._counter += 1
        material = KbMaterial(
            material_id=KbMaterialId(f"kb-{self._counter}"),
            subject_id=subject_id,
            content_text=content_text,
            source_label=source_label,
            created_by=created_by,
            created_at=datetime(2026, 7, 8, 12, 0, tzinfo=UTC),
            source_version=SourceVersion(f"kb-v{self._counter}"),
        )
        self.materials.append(material)
        return KbMaterialWritten(material=material)

    async def list_materials(self, *, subject_id: SubjectId) -> tuple[KbMaterial, ...]:
        return tuple(
            material for material in reversed(self.materials) if material.subject_id == subject_id
        )
