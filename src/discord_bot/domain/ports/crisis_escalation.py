"""Crisis escalation port — teacher crisis threads and crisis-only thread commands."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.models import (
    CrisisEscalationResult,
    CrisisPackage,
    CrisisThreadCommandRequest,
    CrisisThreadCommandResult,
)


class CrisisEscalation(Protocol):
    """Escalate crisis turns and handle restricted crisis-thread commands."""

    async def escalate(self, package: CrisisPackage) -> CrisisEscalationResult:
        """Create or update the teacher crisis thread for the package's case."""

    async def handle_thread_text_command(
        self,
        request: CrisisThreadCommandRequest,
    ) -> CrisisThreadCommandResult:
        """Run one crisis-thread text command scoped to its active case."""
