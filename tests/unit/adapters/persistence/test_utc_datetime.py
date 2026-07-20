"""Unit tests for UtcDateTime coercion."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.adapters.persistence.utc_datetime import UtcDateTime


def test_process_result_value_accepts_postgres_style_varchar_timestamp() -> None:
    column = UtcDateTime()
    value = column.process_result_value("2026-07-20 03:23:31.698301+00", None)

    assert value == datetime(2026, 7, 20, 3, 23, 31, 698301, tzinfo=UTC)


def test_process_result_value_accepts_naive_datetime_as_utc() -> None:
    column = UtcDateTime()
    value = column.process_result_value(datetime(2026, 7, 20, 3, 23, 31), None)

    assert value == datetime(2026, 7, 20, 3, 23, 31, tzinfo=UTC)


def test_process_result_value_preserves_aware_datetime() -> None:
    column = UtcDateTime()
    original = datetime(2026, 7, 20, 3, 23, 31, tzinfo=UTC)

    assert column.process_result_value(original, None) is original
