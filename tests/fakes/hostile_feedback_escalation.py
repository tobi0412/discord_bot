"""In-memory HostileFeedbackEscalation fake for tests."""

from __future__ import annotations

from discord_bot.domain.feedback import (
    HostileFeedbackEscalationResult,
    HostileFeedbackNotice,
    HostileFeedbackNotified,
    HostileFeedbackNotifyFailed,
    HostileFeedbackNotifyUnavailable,
)


class FakeHostileFeedbackEscalation:
    """Records hostile-feedback notices and supports configurable failure modes."""

    def __init__(
        self,
        *,
        unavailable: bool = False,
        fail_reason: str | None = None,
    ) -> None:
        self.unavailable = unavailable
        self.fail_reason = fail_reason
        self.notices: list[HostileFeedbackNotice] = []

    async def notify(self, notice: HostileFeedbackNotice) -> HostileFeedbackEscalationResult:
        self.notices.append(notice)
        if self.unavailable:
            return HostileFeedbackNotifyUnavailable()
        if self.fail_reason is not None:
            return HostileFeedbackNotifyFailed(reason=self.fail_reason)
        return HostileFeedbackNotified()
