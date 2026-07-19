"""In-memory CrisisCaseStore fake for tests."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from discord_bot.domain.crisis import (
    CrisisCase,
    CrisisCaseClosureAudit,
    CrisisPackage,
    CrisisTranscriptAccessAudit,
)
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisThreadRef,
    SubjectId,
    UserId,
)


class FakeCrisisCaseStore:
    """Active crisis cases keyed by user_id + subject_id."""

    def __init__(self) -> None:
        self._cases: dict[tuple[UserId, SubjectId], CrisisCase] = {}
        self._safety_holds: dict[tuple[UserId, SubjectId], datetime] = {}
        self.audits: list[CrisisTranscriptAccessAudit] = []
        self.closure_audits: list[CrisisCaseClosureAudit] = []
        self._counter = 0

    def seed_active_case(self, case: CrisisCase) -> None:
        self._cases[(case.user_id, case.subject_id)] = case

    def seed_safety_hold(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        safety_hold_until: datetime,
    ) -> None:
        self._safety_holds[(user_id, subject_id)] = safety_hold_until

    async def find_active_case(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> CrisisCase | None:
        return self._cases.get((user_id, subject_id))

    async def create_active_case(self, package: CrisisPackage) -> CrisisCase:
        self._counter += 1
        case = CrisisCase(
            case_id=CrisisCaseId(f"case-{self._counter}"),
            user_id=package.user_id,
            subject_id=package.subject_id,
            crisis_level=package.crisis_level,
            opened_at=package.occurred_at,
        )
        self._cases[(case.user_id, case.subject_id)] = case
        return case

    async def save_thread_ref(
        self,
        *,
        case_id: CrisisCaseId,
        thread_ref: CrisisThreadRef,
    ) -> None:
        for key, case in self._cases.items():
            if case.case_id == case_id:
                self._cases[key] = replace(case, thread_ref=thread_ref)

    async def find_active_case_by_thread_ref(
        self,
        thread_ref: CrisisThreadRef,
    ) -> CrisisCase | None:
        for case in self._cases.values():
            if case.thread_ref == thread_ref:
                return case
        return None

    async def record_transcript_access_audit(
        self,
        audit: CrisisTranscriptAccessAudit,
    ) -> None:
        self.audits.append(audit)

    async def close_active_case(
        self,
        *,
        case_id: CrisisCaseId,
        closed_by_user_id: UserId,
        closed_at: datetime,
        safety_hold_until: datetime,
    ) -> CrisisCaseClosureAudit | None:
        for key, case in tuple(self._cases.items()):
            if case.case_id != case_id:
                continue
            del self._cases[key]
            self._safety_holds[(case.user_id, case.subject_id)] = safety_hold_until
            audit = CrisisCaseClosureAudit(
                case_id=case_id,
                closed_by_user_id=closed_by_user_id,
                closed_at=closed_at,
                safety_hold_until=safety_hold_until,
            )
            self.closure_audits.append(audit)
            return audit
        return None

    async def safety_hold_until(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> datetime | None:
        return self._safety_holds.get((user_id, subject_id))
