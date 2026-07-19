"""SQLAlchemy implementation of DigestDeliveryLog."""

from __future__ import annotations

import asyncio
from datetime import date

from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.models import DigestDeliveryRow
from discord_bot.adapters.persistence.session_locks import session_lock
from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.digest_delivery_log import DigestDeliveryLog


class SqlAlchemyDigestDeliveryLog(DigestDeliveryLog):
    """Persist weekly digest deliveries keyed by subject_id + slot date."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._lock = session_lock(session)

    async def was_sent(self, *, subject_id: SubjectId, on_date: date) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._was_sent_sync, subject_id, on_date)

    def _was_sent_sync(self, subject_id: SubjectId, on_date: date) -> bool:
        row = self._session.get(DigestDeliveryRow, (str(subject_id), on_date.isoformat()))
        return row is not None

    async def record_sent(self, *, subject_id: SubjectId, on_date: date) -> None:
        async with self._lock:
            await asyncio.to_thread(self._record_sent_sync, subject_id, on_date)

    def _record_sent_sync(self, subject_id: SubjectId, on_date: date) -> None:
        self._session.merge(
            DigestDeliveryRow(subject_id=str(subject_id), sent_on=on_date.isoformat())
        )
        self._session.commit()
