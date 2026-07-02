"""In-memory OutboundDispatcher fake for tests."""

from __future__ import annotations

from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchResult,
    OutboundDispatchUnavailable,
)


class FakeOutboundDispatcher(OutboundDispatcher):
    """Records publish attempts and supports configurable failure modes."""

    def __init__(
        self,
        *,
        unavailable: bool = False,
        fail_reason: str | None = None,
    ) -> None:
        self.unavailable = unavailable
        self.fail_reason = fail_reason
        self.publishes: list[OutboundDispatchRequest] = []

    async def dispatch(self, request: OutboundDispatchRequest) -> OutboundDispatchResult:
        if self.unavailable:
            return OutboundDispatchUnavailable()
        self.publishes.append(request)
        if self.fail_reason is not None:
            return OutboundDispatchFailed(reason=self.fail_reason)
        return OutboundDispatchDelivered()
