"""Unit tests for Config Store date milestone parsing and horizons."""

from __future__ import annotations

from datetime import date

from discord_bot.domain.config_date_milestones import (
    matching_reminder_horizons,
    parse_config_date_milestones,
    parse_milestone_date,
    reminder_dedup_key,
)


def test_parse_named_lines_with_common_es_formats() -> None:
    today = date(2026, 7, 21)
    text = (
        "Parcial 1: 20-ago\n"
        "TP2 = 30/09/2026\n"
        "Recuperatorio: 15 de octubre\n"
        "nota libre sin fecha\n"
        "Rango: 1 al 5 ago\n"
    )

    milestones = parse_config_date_milestones(text, today=today)

    assert [(m.label, m.event_date) for m in milestones] == [
        ("Parcial 1", date(2026, 8, 20)),
        ("TP2", date(2026, 9, 30)),
        ("Recuperatorio", date(2026, 10, 15)),
    ]


def test_parse_milestone_date_fails_closed_on_ranges() -> None:
    today = date(2026, 7, 21)
    assert parse_milestone_date("1 al 5 ago", today=today) is None
    assert parse_milestone_date("1–5 ago", today=today) is None


def test_matching_reminder_horizons_uses_bands_with_catch_up() -> None:
    today = date(2026, 7, 21)
    # Exact band edges.
    assert matching_reminder_horizons(event_date=date(2026, 8, 20), today=today) == (30,)
    assert matching_reminder_horizons(event_date=date(2026, 7, 28), today=today) == (7,)
    assert matching_reminder_horizons(event_date=date(2026, 7, 22), today=today) == (1,)
    # Catch-up inside the 30-day band (missed the exact day-30 tick).
    assert matching_reminder_horizons(event_date=date(2026, 8, 15), today=today) == (30,)
    # Between bands / past the event → nothing.
    assert matching_reminder_horizons(event_date=date(2026, 7, 21), today=today) == ()
    assert matching_reminder_horizons(event_date=date(2026, 7, 20), today=today) == ()


def test_local_today_uses_course_timezone() -> None:
    from datetime import UTC, datetime

    from discord_bot.domain.config_date_milestones import local_today

    # 2026-07-21 02:30 UTC is still 2026-07-20 23:30 in Buenos Aires (UTC−3).
    now = datetime(2026, 7, 21, 2, 30, tzinfo=UTC)
    assert local_today(now, timezone_name="America/Argentina/Buenos_Aires") == date(2026, 7, 20)
    assert local_today(now, timezone_name="UTC") == date(2026, 7, 21)


def test_reminder_dedup_key_is_stable() -> None:
    key = reminder_dedup_key(
        user_id="u1",
        label="Parcial 1",
        horizon_days=7,
        event_date=date(2026, 8, 20),
    )
    assert key == "u1:parcial-1:7d:2026-08-20"
