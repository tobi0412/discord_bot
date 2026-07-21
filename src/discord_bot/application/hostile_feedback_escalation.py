"""Escalate hostile voluntary feedback to the teacher digest surface."""

from __future__ import annotations

from discord_bot.domain.feedback import (
    HostileFeedbackEscalationResult,
    HostileFeedbackNotice,
    HostileFeedbackNotified,
    HostileFeedbackNotifyFailed,
    HostileFeedbackNotifyUnavailable,
    format_hostile_moderation_notice,
)
from discord_bot.domain.models import AssistanceMode, DiscordSurface, UserId
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)

# Synthetic actor for system moderation publishes (same pattern as weekly digests).
MODERATION_USER = UserId("feedback-moderation")


class HostileFeedbackEscalationService:
    """Publish one anonymized moderation notice to ``teacher_digest``."""

    def __init__(self, *, outbound_dispatcher: OutboundDispatcher) -> None:
        self._outbound_dispatcher = outbound_dispatcher

    async def notify(self, notice: HostileFeedbackNotice) -> HostileFeedbackEscalationResult:
        if not notice.excerpts:
            return HostileFeedbackNotifyFailed(reason="empty_excerpts")

        body = format_hostile_moderation_notice(excerpts=notice.excerpts)
        result = await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.surface(DiscordSurface.TEACHER_DIGEST),
                subject_id=notice.subject_id,
                user_id=MODERATION_USER,
            )
        )
        if isinstance(result, OutboundDispatchDelivered):
            return HostileFeedbackNotified()
        if result.is_unavailable():
            return HostileFeedbackNotifyUnavailable()
        reason = result.delivery_failure_reason() or "delivery_failed"
        return HostileFeedbackNotifyFailed(reason=reason)
