"""In-memory CrisisLevelLlm fake for tests."""

from __future__ import annotations

from discord_bot.domain.models import CrisisLevel
from discord_bot.domain.ports.crisis_level_llm import (
    CrisisLevelLlm,
    CrisisLevelUnavailable,
)


class FakeCrisisLevelLlm(CrisisLevelLlm):
    """Returns a scripted ``CrisisLevel`` or signals unavailable."""

    def __init__(
        self,
        *,
        responses: dict[str, CrisisLevel] | None = None,
        default_level: CrisisLevel | None = None,
        unavailable: bool = False,
    ) -> None:
        self._responses = responses or {}
        self._default_level = default_level
        self._unavailable = unavailable

    async def classify(
        self,
        *,
        message: str,
        system: str,
        logical_caller: str | None = None,
    ) -> CrisisLevel | CrisisLevelUnavailable:
        _ = system, logical_caller
        if self._unavailable:
            return CrisisLevelUnavailable()
        if message in self._responses:
            return self._responses[message]
        if self._default_level is not None:
            return self._default_level
        return CrisisLevelUnavailable()
