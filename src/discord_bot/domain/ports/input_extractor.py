"""Current-message student code extraction contract."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from discord_bot.domain.models import (
    InputExtractionRejected,
    ValidatedCode,
)


@dataclass(frozen=True, slots=True)
class StudentCodeAttachment:
    """SDK-free descriptor for one attachment on the directed message."""

    filename: str
    size: int
    read: Callable[[], Awaitable[bytes]]


@dataclass(frozen=True, slots=True)
class InputExtractionCompleted:
    """Sanitized routing text and optional current-message code."""

    message: str
    validated_code: ValidatedCode | None


InputExtractionResult = InputExtractionCompleted | InputExtractionRejected


class InputExtractor(Protocol):
    """Extract code only from the current directed student message."""

    async def extract(
        self,
        *,
        message: str,
        attachments: Sequence[StudentCodeAttachment] = (),
    ) -> InputExtractionResult:
        """Return sanitized routing text plus code, or a safe rejection."""
