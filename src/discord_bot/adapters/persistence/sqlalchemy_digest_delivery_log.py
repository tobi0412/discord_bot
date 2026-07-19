"""SQLAlchemy implementation of DigestDeliveryLog."""

from __future__ import annotations

from datetime import date

from discord_bot.adapters.persistence.models import DigestDeliveryRow
from discord_bot.adapters.persistence.session_scope import AsyncSessionFactory, session_scope
from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.digest_delivery_log import DigestDeliveryLog


class SqlAlchemyDigestDeliveryLog(DigestDeliveryLog):
    """Persist weekly digest deliveries keyed by subject_id + slot date."""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def was_sent(self, *, subject_id: SubjectId, on_date: date) -> bool:
        async with session_scope(self._session_factory) as session:
            row = await session.get(DigestDeliveryRow, (str(subject_id), on_date))
            return row is not None

    async def record_sent(self, *, subject_id: SubjectId, on_date: date) -> None:
        async with session_scope(self._session_factory) as session:
            await session.merge(DigestDeliveryRow(subject_id=str(subject_id), sent_on=on_date))
