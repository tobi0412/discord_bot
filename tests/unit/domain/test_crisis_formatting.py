"""Unit tests for crisis domain formatting helpers."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.domain.crisis import format_crisis_case_closed_notice
from discord_bot.domain.models import CrisisCaseId, UserId


def test_format_crisis_case_closed_notice_uses_discord_timestamps() -> None:
    hold_until = datetime(2026, 7, 28, 14, 30, tzinfo=UTC)

    notice = format_crisis_case_closed_notice(
        case_id=CrisisCaseId("case-1"),
        closed_by_user_id=UserId("teacher-1"),
        safety_hold_until=hold_until,
    )

    assert "<t:1785249000:F> (<t:1785249000:R>)" in notice
    assert hold_until.isoformat() not in notice
