"""Scheduled session-retention sweep port."""

from __future__ import annotations

from typing import Protocol


class RetentionSweepRunner(Protocol):
    """Close expired sessions that receive no later student turn."""

    async def run_sweep(self) -> int:
        """Return the number of expired sessions closed."""
