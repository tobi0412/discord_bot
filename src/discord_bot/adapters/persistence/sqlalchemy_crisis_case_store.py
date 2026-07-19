"""SQLAlchemy implementation of CrisisCaseStore."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import select

from discord_bot.adapters.persistence.models import (
    CrisisCaseRow,
    CrisisTranscriptAccessAuditRow,
)
from discord_bot.adapters.persistence.session_scope import AsyncSessionFactory, session_scope
from discord_bot.domain.crisis import (
    CrisisCase,
    CrisisCaseClosureAudit,
    CrisisPackage,
    CrisisTranscriptAccessAudit,
)
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisLevel,
    CrisisThreadRef,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.crisis_case_store import CrisisCaseStore


def _default_case_id() -> CrisisCaseId:
    return CrisisCaseId(uuid.uuid4().hex[:12])


class SqlAlchemyCrisisCaseStore(CrisisCaseStore):
    """Persist restricted crisis cases and access audits in the database."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        *,
        case_id_factory: Callable[[], CrisisCaseId] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._case_id_factory = case_id_factory or _default_case_id

    async def find_active_case(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> CrisisCase | None:
        async with session_scope(self._session_factory) as session:
            row = await session.scalar(
                select(CrisisCaseRow).where(
                    CrisisCaseRow.user_id == str(user_id),
                    CrisisCaseRow.subject_id == str(subject_id),
                    CrisisCaseRow.active.is_(True),
                ),
            )
            return None if row is None else _row_to_case(row)

    async def create_active_case(self, package: CrisisPackage) -> CrisisCase:
        case = CrisisCase(
            case_id=self._case_id_factory(),
            user_id=package.user_id,
            subject_id=package.subject_id,
            crisis_level=package.crisis_level,
            opened_at=package.occurred_at,
        )
        async with session_scope(self._session_factory) as session:
            session.add(
                CrisisCaseRow(
                    case_id=str(case.case_id),
                    user_id=str(case.user_id),
                    subject_id=str(case.subject_id),
                    crisis_level=case.crisis_level.value,
                    opened_at=case.opened_at,
                    thread_ref=None,
                    active=True,
                )
            )
            return case

    async def save_thread_ref(
        self,
        *,
        case_id: CrisisCaseId,
        thread_ref: CrisisThreadRef,
    ) -> None:
        async with session_scope(self._session_factory) as session:
            row = await session.get(CrisisCaseRow, str(case_id))
            if row is None:
                return
            row.thread_ref = str(thread_ref)

    async def find_active_case_by_thread_ref(
        self,
        thread_ref: CrisisThreadRef,
    ) -> CrisisCase | None:
        async with session_scope(self._session_factory) as session:
            row = await session.scalar(
                select(CrisisCaseRow).where(
                    CrisisCaseRow.thread_ref == str(thread_ref),
                    CrisisCaseRow.active.is_(True),
                ),
            )
            return None if row is None else _row_to_case(row)

    async def record_transcript_access_audit(
        self,
        audit: CrisisTranscriptAccessAudit,
    ) -> None:
        async with session_scope(self._session_factory) as session:
            session.add(
                CrisisTranscriptAccessAuditRow(
                    case_id=str(audit.case_id),
                    requester_user_id=str(audit.requester_user_id),
                    requested_at=audit.requested_at,
                    outcome=audit.outcome,
                    message_count=audit.message_count,
                )
            )

    async def close_active_case(
        self,
        *,
        case_id: CrisisCaseId,
        closed_by_user_id: UserId,
        closed_at: datetime,
        safety_hold_until: datetime,
    ) -> CrisisCaseClosureAudit | None:
        async with session_scope(self._session_factory) as session:
            row = await session.get(CrisisCaseRow, str(case_id))
            if row is None or not row.active:
                return None
            row.active = False
            row.closed_by_user_id = str(closed_by_user_id)
            row.closed_at = closed_at
            row.safety_hold_until = safety_hold_until
            return CrisisCaseClosureAudit(
                case_id=case_id,
                closed_by_user_id=closed_by_user_id,
                closed_at=closed_at,
                safety_hold_until=safety_hold_until,
            )

    async def safety_hold_until(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> datetime | None:
        async with session_scope(self._session_factory) as session:
            row = await session.scalar(
                select(CrisisCaseRow)
                .where(
                    CrisisCaseRow.user_id == str(user_id),
                    CrisisCaseRow.subject_id == str(subject_id),
                    CrisisCaseRow.safety_hold_until.is_not(None),
                )
                .order_by(CrisisCaseRow.safety_hold_until.desc())
            )
            if row is None or row.safety_hold_until is None:
                return None
            return row.safety_hold_until


def _row_to_case(row: CrisisCaseRow) -> CrisisCase:
    return CrisisCase(
        case_id=CrisisCaseId(row.case_id),
        user_id=UserId(row.user_id),
        subject_id=SubjectId(row.subject_id),
        crisis_level=CrisisLevel(row.crisis_level),
        opened_at=row.opened_at,
        thread_ref=CrisisThreadRef(row.thread_ref) if row.thread_ref is not None else None,
    )
