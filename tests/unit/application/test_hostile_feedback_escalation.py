"""Unit tests for HostileFeedbackEscalationService."""

from __future__ import annotations

from discord_bot.application.hostile_feedback_escalation import (
    MODERATION_USER,
    HostileFeedbackEscalationService,
)
from discord_bot.domain.feedback import (
    FeedbackAxis,
    HostileFeedbackNotice,
    HostileFeedbackNotified,
    HostileFeedbackNotifyFailed,
    HostileFeedbackNotifyUnavailable,
    format_hostile_moderation_notice,
)
from discord_bot.domain.models import AssistanceMode, DiscordSurface, SubjectId
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher

SUBJECT = SubjectId("algebra")


def test_format_hostile_moderation_notice_lists_axis_excerpts() -> None:
    body = format_hostile_moderation_notice(
        excerpts=(
            (FeedbackAxis.CURSADA, "el profesor es un inútil"),
            (FeedbackAxis.ASISTENTE, "el bot es una porquería"),
        )
    )

    assert "Moderación: feedback con ataque personal recibido." in body
    assert 'cursada: "el profesor es un inútil"' in body
    assert 'asistente: "el bot es una porquería"' in body
    assert "Anónimo" in body


async def test_notify_publishes_to_teacher_digest_without_student_identity() -> None:
    dispatcher = FakeOutboundDispatcher()
    service = HostileFeedbackEscalationService(outbound_dispatcher=dispatcher)
    notice = HostileFeedbackNotice(
        subject_id=SUBJECT,
        excerpts=((FeedbackAxis.CURSADA, "ataque personal"),),
    )

    result = await service.notify(notice)

    assert isinstance(result, HostileFeedbackNotified)
    assert len(dispatcher.publishes) == 1
    request = dispatcher.publishes[0]
    assert request.subject_id == SUBJECT
    assert request.user_id == MODERATION_USER
    assert request.assistance_mode is AssistanceMode.NORMAL
    assert request.publish_target == PublishTarget.surface(DiscordSurface.TEACHER_DIGEST)
    assert 'cursada: "ataque personal"' in request.body


async def test_notify_empty_excerpts_fails_without_dispatch() -> None:
    dispatcher = FakeOutboundDispatcher()
    service = HostileFeedbackEscalationService(outbound_dispatcher=dispatcher)

    result = await service.notify(HostileFeedbackNotice(subject_id=SUBJECT, excerpts=()))

    assert isinstance(result, HostileFeedbackNotifyFailed)
    assert result.reason == "empty_excerpts"
    assert dispatcher.publishes == []


async def test_notify_maps_dispatcher_unavailable() -> None:
    dispatcher = FakeOutboundDispatcher(unavailable=True)
    service = HostileFeedbackEscalationService(outbound_dispatcher=dispatcher)

    result = await service.notify(
        HostileFeedbackNotice(
            subject_id=SUBJECT,
            excerpts=((FeedbackAxis.MATERIAL, "odio"),),
        )
    )

    assert isinstance(result, HostileFeedbackNotifyUnavailable)


async def test_notify_maps_dispatcher_failure() -> None:
    dispatcher = FakeOutboundDispatcher(fail_reason="channel_missing")
    service = HostileFeedbackEscalationService(outbound_dispatcher=dispatcher)

    result = await service.notify(
        HostileFeedbackNotice(
            subject_id=SUBJECT,
            excerpts=((FeedbackAxis.MATERIAL, "odio"),),
        )
    )

    assert isinstance(result, HostileFeedbackNotifyFailed)
    assert result.reason == "channel_missing"
