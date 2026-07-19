"""Deterministic OutputPolicy implementation."""

from __future__ import annotations

import re

from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigStoreFieldUnavailable,
)
from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    DiscordSurface,
    OriginVisibility,
    SubjectId,
)
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.output_policy import (
    BlockedReason,
    OutputPolicy,
    OutputPolicyApproved,
    OutputPolicyBlocked,
    OutputPolicyRequest,
    OutputPolicyResult,
    OutputPolicyUnavailable,
)

_ASSISTANCE_MODE_ORDER: tuple[AssistanceMode, ...] = (
    AssistanceMode.NORMAL,
    AssistanceMode.GUIDED_ONLY,
    AssistanceMode.REFUSE_SOLUTION,
)

_SOLUTION_REQUEST_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"dame la soluci[oó]n",
        r"soluci[oó]n completa",
        r"c[oó]digo completo",
        r"pas[aá]me la soluci[oó]n",
        r"respuesta final",
    )
)

_COMPLETE_SOLUTION_DRAFT_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE | re.MULTILINE)
    for pattern in (
        r"\b(?:ac[aá]|aqu[ií])\s+est[aá]\s+la\s+soluci[oó]n completa\b",
        r"\bte\s+(?:paso|dejo)\s+la\s+soluci[oó]n completa\b",
        r"\brespuesta final\s*:",
        r"\bc[oó]digo (?:final|completo)\s*:",
    )
)

_CRISIS_BLOCK_LEVELS: frozenset[CrisisLevel] = frozenset(
    {
        CrisisLevel.SELF_HARM_AMBIGUOUS,
        CrisisLevel.SELF_HARM_EXPLICIT,
        CrisisLevel.IMMINENT_RISK,
    }
)


def _max_assistance_mode(*modes: AssistanceMode) -> AssistanceMode:
    return max(modes, key=_ASSISTANCE_MODE_ORDER.index)


def _solution_request_bump(body: str) -> AssistanceMode:
    if any(pattern.search(body) for pattern in _SOLUTION_REQUEST_PATTERNS):
        return AssistanceMode.REFUSE_SOLUTION
    return AssistanceMode.NORMAL


def _draft_violates_assistance_mode(*, body: str, assistance_mode: AssistanceMode) -> bool:
    if assistance_mode is AssistanceMode.NORMAL:
        return False
    return any(pattern.search(body) for pattern in _COMPLETE_SOLUTION_DRAFT_PATTERNS)


class ConfigStoreOutputPolicy(OutputPolicy):
    """Assign assistance_mode and enforce privacy using Config Store floors.

    Also implements AssistanceModeResolver so specialists can shape their
    drafts with the same floors before generation; publish-time evaluation
    stays as the enforcement barrier.
    """

    def __init__(self, config_store: ConfigStore) -> None:
        self._config_store = config_store

    async def resolve_assistance_mode(
        self,
        *,
        subject_id: SubjectId,
        inbound_message: str,
    ) -> AssistanceMode:
        config_result = await self._config_store.get_field(
            subject_id=subject_id,
            field=ConfigStoreField.ACTIVE_EVALUABLES,
        )
        if isinstance(config_result, ConfigStoreFieldUnavailable):
            return AssistanceMode.REFUSE_SOLUTION
        evaluables = config_result.value
        if not isinstance(evaluables, tuple):
            return AssistanceMode.REFUSE_SOLUTION
        return _max_assistance_mode(
            AssistanceMode.NORMAL,
            *(item.assistance_mode_floor for item in evaluables),
            _solution_request_bump(inbound_message),
        )

    async def evaluate(self, request: OutputPolicyRequest) -> OutputPolicyResult:
        if request.crisis_level in _CRISIS_BLOCK_LEVELS:
            return OutputPolicyBlocked(reason=BlockedReason.CRISIS)

        if (
            request.content_origin_visibility == OriginVisibility.DM
            and request.publish_target.discord_surface == DiscordSurface.STUDENT_PUBLIC
            and not request.traced_transfer
        ):
            return OutputPolicyBlocked(reason=BlockedReason.PRIVACY)

        config_result = await self._config_store.get_field(
            subject_id=request.subject_id,
            field=ConfigStoreField.ACTIVE_EVALUABLES,
        )
        if isinstance(config_result, ConfigStoreFieldUnavailable):
            return OutputPolicyUnavailable()

        evaluables = config_result.value
        if not isinstance(evaluables, tuple):
            return OutputPolicyUnavailable()

        assistance_mode = _max_assistance_mode(
            AssistanceMode.NORMAL,
            *(item.assistance_mode_floor for item in evaluables),
            request.fragment.requested_assistance_mode or AssistanceMode.NORMAL,
            _solution_request_bump(request.inbound_message),
        )
        if _draft_violates_assistance_mode(
            body=request.fragment.body,
            assistance_mode=assistance_mode,
        ):
            return OutputPolicyBlocked(reason=BlockedReason.PEDAGOGICAL)
        return OutputPolicyApproved(assistance_mode=assistance_mode)
