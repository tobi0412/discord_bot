"""Crisis case store port."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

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


class CrisisCaseStore(Protocol):
    """Restricted crisis state keyed by user_id + subject_id."""

    async def find_active_case(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> CrisisCase | None:
        """Return the active crisis case for a student in a subject, if any."""

    async def create_active_case(self, package: CrisisPackage) -> CrisisCase:
        """Create and return a new active crisis case for the package."""

    async def save_thread_ref(
        self,
        *,
        case_id: CrisisCaseId,
        thread_ref: CrisisThreadRef,
    ) -> None:
        """Persist the Discord teacher crisis thread reference on a case."""

    async def find_active_case_by_thread_ref(
        self,
        thread_ref: CrisisThreadRef,
    ) -> CrisisCase | None:
        """Return the active case that owns a teacher crisis thread, if any."""

    async def record_transcript_access_audit(
        self,
        audit: CrisisTranscriptAccessAudit,
    ) -> None:
        """Record crisis-purpose transcript access without storing transcript content."""

    async def close_active_case(
        self,
        *,
        case_id: CrisisCaseId,
        closed_by_user_id: UserId,
        closed_at: datetime,
        safety_hold_until: datetime,
    ) -> CrisisCaseClosureAudit | None:
        """Close an active case and record restricted closure audit metadata."""

    async def safety_hold_until(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> datetime | None:
        """Return the latest safety hold deadline for a student in a subject."""
