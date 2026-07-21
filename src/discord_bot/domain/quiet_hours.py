"""Shared quiet-hours window check for proactive contact schedules."""

from __future__ import annotations

from datetime import datetime, time


def in_quiet_hours(*, now: datetime, start: time, end: time) -> bool:
    """Whether local wall-clock time falls in a same-day or overnight quiet window."""
    current = now.timetz().replace(tzinfo=None)
    if start <= end:
        return start <= current < end
    return current >= start or current < end
