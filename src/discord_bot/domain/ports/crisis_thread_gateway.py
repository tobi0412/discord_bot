"""Crisis thread gateway port."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from discord_bot.domain.crisis import (
    CrisisPackage,
    CrisisThreadCreationResult,
    CrisisThreadUpdateResult,
    CrisisTranscriptExpansion,
    CrisisTranscriptExpansionPublishResult,
)
from discord_bot.domain.models import CrisisCaseId, CrisisThreadRef, UserId


class CrisisThreadGateway(Protocol):
    """Create and update restricted teacher crisis threads."""

    async def create_thread(self, package: CrisisPackage) -> CrisisThreadCreationResult:
        """Create a teacher crisis thread and publish its initial package."""

    async def update_thread(
        self,
        *,
        thread_ref: CrisisThreadRef,
        package: CrisisPackage,
    ) -> CrisisThreadUpdateResult:
        """Publish an update to an existing teacher crisis thread."""

    async def publish_transcript_expansion(
        self,
        *,
        thread_ref: CrisisThreadRef,
        expansion: CrisisTranscriptExpansion,
    ) -> CrisisTranscriptExpansionPublishResult:
        """Publish a DM history expansion in the same teacher crisis thread."""

    async def publish_case_closed_notice(
        self,
        *,
        thread_ref: CrisisThreadRef,
        case_id: CrisisCaseId,
        closed_by_user_id: UserId,
        safety_hold_until: datetime,
    ) -> CrisisThreadUpdateResult:
        """Publish a closure confirmation in the same teacher crisis thread."""
