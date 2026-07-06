"""Operations-facing seam for final outbound delivery outcomes."""

from __future__ import annotations

from typing import Protocol

from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchRequest,
    OutboundDispatchResult,
)


class OutboundDeliveryObserver(Protocol):
    """Record one final delivery outcome for operations."""

    def record_final_outcome(
        self,
        request: OutboundDispatchRequest,
        result: OutboundDispatchResult,
        *,
        attempts: int,
    ) -> None:
        """Emit the final outcome after retry policy is applied."""
