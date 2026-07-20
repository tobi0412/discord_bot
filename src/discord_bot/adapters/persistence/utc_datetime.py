"""Timezone-aware datetime column type for SQLite + Postgres."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, TypeDecorator


class UtcDateTime(TypeDecorator[datetime]):
    """Store timezone-aware datetimes; coerce naive or string reads to UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, str):
            value = _parse_datetime(value)
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value

    def process_result_value(self, value: datetime | str | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, str):
            value = _parse_datetime(value)
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


def _parse_datetime(value: str) -> datetime:
    """Parse ISO-ish timestamps produced by drivers or legacy varchar columns."""
    normalized = value.strip().replace("Z", "+00:00")
    # Postgres text dumps often look like "2026-07-20 03:23:31.698301+00"
    if normalized.endswith(("+00", "-00")) and not normalized.endswith(("+00:00", "-00:00")):
        normalized = f"{normalized}:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed
