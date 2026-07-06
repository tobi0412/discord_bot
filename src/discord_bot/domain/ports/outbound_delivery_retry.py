"""Retry policy port for bounded outbound send retries."""

from __future__ import annotations

from typing import Protocol


class OutboundDeliveryRetryPolicy(Protocol):
    """Classify transient HTTP statuses and expose bounded backoff."""

    @property
    def max_attempts(self) -> int:
        """Maximum send attempts including the first try."""

    def backoff_seconds(self, attempt_index: int) -> float:
        """Seconds to wait before attempt_index + 1 (0-based after a failed try)."""

    def is_transient_http_status(self, status: int) -> bool:
        """Return whether an HTTP status from a send failure may be retried."""
