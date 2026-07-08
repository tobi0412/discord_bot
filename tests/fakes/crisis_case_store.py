"""In-memory CrisisCaseStore fake for tests."""

from __future__ import annotations

from discord_bot.domain.models import (
    CrisisCase,
    CrisisCaseId,
    CrisisPackage,
    CrisisThreadRef,
    CrisisTranscriptAccessAudit,
    SubjectId,
    UserId,
)


class FakeCrisisCaseStore:
    """Active crisis cases keyed by user_id + subject_id."""

    def __init__(self) -> None:
        self._cases: dict[tuple[UserId, SubjectId], CrisisCase] = {}
        self.audits: list[CrisisTranscriptAccessAudit] = []
        self._counter = 0

    def seed_active_case(self, case: CrisisCase) -> None:
        self._cases[(case.user_id, case.subject_id)] = case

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
                self._cases[key] = case.with_thread_ref(thread_ref)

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
