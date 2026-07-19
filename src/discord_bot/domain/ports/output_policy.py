"""Output policy port — privacy and pedagogical limits before publish."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    OriginVisibility,
    SubjectId,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.turn import SpecialistReply


class BlockedReason(StrEnum):
    PRIVACY = "privacy"
    PEDAGOGICAL = "pedagogical"
    CRISIS = "crisis"


@dataclass(frozen=True, slots=True)
class OutputPolicyRequest:
    """Inputs for one fragment policy evaluation."""

    fragment: SpecialistReply
    inbound_message: str
    subject_id: SubjectId
    content_origin_visibility: OriginVisibility
    publish_target: PublishTarget
    crisis_level: CrisisLevel = CrisisLevel.NONE
    traced_transfer: bool = False


@dataclass(frozen=True, slots=True)
class OutputPolicyApproved:
    """Fragment may proceed to dispatch with assigned assistance mode."""

    assistance_mode: AssistanceMode

    def block_reason_value(self) -> str | None:
        return None

    def approved_assistance_mode(self) -> AssistanceMode | None:
        return self.assistance_mode


@dataclass(frozen=True, slots=True)
class OutputPolicyBlocked:
    """Fragment must not publish."""

    reason: BlockedReason

    def block_reason_value(self) -> str | None:
        return self.reason.value

    def approved_assistance_mode(self) -> AssistanceMode | None:
        return None


@dataclass(frozen=True, slots=True)
class OutputPolicyUnavailable:
    """Policy cannot run; fail closed — no publish."""

    def block_reason_value(self) -> str | None:
        return None

    def approved_assistance_mode(self) -> AssistanceMode | None:
        return None


OutputPolicyResult = OutputPolicyApproved | OutputPolicyBlocked | OutputPolicyUnavailable


class OutputPolicy(Protocol):
    """Validate privacy and pedagogical limits; assign assistance_mode."""

    async def evaluate(self, request: OutputPolicyRequest) -> OutputPolicyResult:
        """Return approval, block reason, or unavailable for one fragment."""
