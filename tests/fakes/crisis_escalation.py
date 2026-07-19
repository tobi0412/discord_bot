"""In-memory CrisisEscalation fake for tests."""

from __future__ import annotations

from discord_bot.domain.crisis import (
    CrisisEscalationCompleted,
    CrisisEscalationResult,
    CrisisEscalationUnavailable,
    CrisisPackage,
    CrisisThreadCommandIgnored,
    CrisisThreadCommandRequest,
    CrisisThreadCommandResult,
)
from discord_bot.domain.models import CrisisThreadRef


class FakeCrisisEscalation:
    """Records escalated packages and thread commands with scriptable outcomes."""

    def __init__(self, *, unavailable: bool = False) -> None:
        self._unavailable = unavailable
        self.escalated: list[CrisisPackage] = []
        self.thread_commands: list[CrisisThreadCommandRequest] = []

    async def escalate(self, package: CrisisPackage) -> CrisisEscalationResult:
        self.escalated.append(package)
        if self._unavailable:
            return CrisisEscalationUnavailable()
        return CrisisEscalationCompleted(thread_ref=CrisisThreadRef("thread-1"))

    async def handle_thread_text_command(
        self,
        request: CrisisThreadCommandRequest,
    ) -> CrisisThreadCommandResult:
        self.thread_commands.append(request)
        if self._unavailable:
            return CrisisThreadCommandIgnored(reason="unavailable")
        return CrisisThreadCommandIgnored(reason="fake")
