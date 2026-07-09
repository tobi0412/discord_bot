"""In-memory trace recorder for observability tests."""

from __future__ import annotations

from discord_bot.domain.ports.observability import TraceEvent, TraceRecorder


class FakeTraceRecorder(TraceRecorder):
    """Collects trace events in memory."""

    def __init__(self, *, fail: bool = False) -> None:
        self.events: list[TraceEvent] = []
        self._fail = fail

    def record(self, event: TraceEvent) -> None:
        if self._fail:
            raise RuntimeError("trace recorder failed")
        self.events.append(event)
