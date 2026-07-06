"""Structured logging observer for final outbound delivery outcomes."""

from __future__ import annotations

import logging

from discord_bot.domain.ports.outbound_delivery_observer import OutboundDeliveryObserver
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchResult,
    OutboundDispatchUnavailable,
)

logger = logging.getLogger(__name__)


class LoggingOutboundDeliveryObserver(OutboundDeliveryObserver):
    """Emit one structured log line per final delivery outcome."""

    def record_final_outcome(
        self,
        request: OutboundDispatchRequest,
        result: OutboundDispatchResult,
        *,
        attempts: int,
    ) -> None:
        match result:
            case OutboundDispatchDelivered():
                outcome = "delivered"
                reason = None
            case OutboundDispatchFailed():
                outcome = "delivery_failed"
                reason = result.reason
            case OutboundDispatchUnavailable():
                outcome = "unavailable"
                reason = None
            case _:
                raise TypeError(f"Unexpected outbound dispatch result: {type(result)!r}")

        logger.info(
            "outbound_delivery subject_id=%s user_id=%s outcome=%s attempts=%s reason=%s",
            request.subject_id,
            request.user_id,
            outcome,
            attempts,
            reason,
        )
