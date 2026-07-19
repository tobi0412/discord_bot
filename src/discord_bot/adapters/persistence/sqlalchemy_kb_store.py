"""SQLAlchemy implementation of KbStore."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.models import KbMaterialRow
from discord_bot.adapters.persistence.session_locks import session_lock
from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.models import (
    KbMaterialId,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.kb_store import (
    KbMaterialWritten,
    KbStore,
    KbWriteResult,
    KbWriteUnavailable,
)

logger = logging.getLogger(__name__)


class SqlAlchemyKbStore(KbStore):
    """Append-only KB material persistence partitioned by subject_id."""

    def __init__(
        self,
        session: Session,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._session = session
        self._now = now or (lambda: datetime.now(UTC))
        self._lock = session_lock(session)

    async def add_material(
        self,
        *,
        subject_id: SubjectId,
        content_text: str,
        source_label: str | None,
        created_by: UserId,
    ) -> KbWriteResult:
        async with self._lock:
            return await asyncio.to_thread(
                self._add_material_sync,
                subject_id=subject_id,
                content_text=content_text,
                source_label=source_label,
                created_by=created_by,
            )

    def _add_material_sync(
        self,
        *,
        subject_id: SubjectId,
        content_text: str,
        source_label: str | None,
        created_by: UserId,
    ) -> KbWriteResult:
        material = KbMaterial(
            material_id=KbMaterialId(uuid.uuid4().hex[:12]),
            subject_id=subject_id,
            content_text=content_text,
            source_label=source_label,
            created_by=created_by,
            created_at=self._now(),
            source_version=SourceVersion(uuid.uuid4().hex[:12]),
        )
        try:
            self._session.add(
                KbMaterialRow(
                    material_id=str(material.material_id),
                    subject_id=str(material.subject_id),
                    content_text=material.content_text,
                    source_label=material.source_label,
                    created_by=str(material.created_by),
                    created_at=material.created_at.isoformat(),
                    source_version=str(material.source_version),
                )
            )
            self._session.commit()
        except SQLAlchemyError:
            logger.exception("kb material write failed")
            self._session.rollback()
            return KbWriteUnavailable()
        return KbMaterialWritten(material=material)

    async def list_materials(self, *, subject_id: SubjectId) -> tuple[KbMaterial, ...]:
        async with self._lock:
            return await asyncio.to_thread(self._list_materials_sync, subject_id)

    def _list_materials_sync(self, subject_id: SubjectId) -> tuple[KbMaterial, ...]:
        rows = self._session.scalars(
            select(KbMaterialRow)
            .where(KbMaterialRow.subject_id == str(subject_id))
            .order_by(KbMaterialRow.created_at.desc()),
        ).all()
        return tuple(_row_to_material(row) for row in rows)


def _row_to_material(row: KbMaterialRow) -> KbMaterial:
    return KbMaterial(
        material_id=KbMaterialId(row.material_id),
        subject_id=SubjectId(row.subject_id),
        content_text=row.content_text,
        source_label=row.source_label,
        created_by=UserId(row.created_by),
        created_at=datetime.fromisoformat(row.created_at),
        source_version=SourceVersion(row.source_version),
    )
