"""Bounded retry policy for transient outbound send failures."""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.domain.outbound_retry_eligibility import (
    is_transient_http_status as transient_http_status_eligible,
)


@dataclass(frozen=True, slots=True)
class BoundedOutboundDeliveryRetryPolicy:
    """Default retry policy: three attempts with 0.5s, 1s, and 2s backoff."""

    max_attempts: int = 3
    backoff_schedule: tuple[float, ...] = (0.5, 1.0, 2.0)

    def backoff_seconds(self, attempt_index: int) -> float:
        if attempt_index < len(self.backoff_schedule):
            return self.backoff_schedule[attempt_index]
        return self.backoff_schedule[-1]

    def is_transient_http_status(self, status: int) -> bool:
        return transient_http_status_eligible(status)
