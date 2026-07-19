"""Deterministic crisis escalation protocol."""

from __future__ import annotations

from datetime import timedelta

from discord_bot.domain.crisis import (
    CrisisCaseClosed,
    CrisisDmHistoryFetchFailed,
    CrisisDmHistoryFetchUnavailable,
    CrisisEscalationCompleted,
    CrisisEscalationFailed,
    CrisisEscalationResult,
    CrisisEscalationUnavailable,
    CrisisPackage,
    CrisisThreadCommandIgnored,
    CrisisThreadCommandRequest,
    CrisisThreadCommandResult,
    CrisisThreadCreated,
    CrisisThreadDeliveryFailed,
    CrisisThreadDeliveryUnavailable,
    CrisisThreadNotFound,
    CrisisThreadUpdated,
    CrisisTranscriptAccessAudit,
    CrisisTranscriptExpansion,
    CrisisTranscriptExpansionFailed,
    CrisisTranscriptExpansionPublished,
    CrisisTranscriptExpansionPublishFailed,
    CrisisTranscriptExpansionPublishUnavailable,
    CrisisTranscriptExpansionUnavailable,
)
from discord_bot.domain.models import CrisisCaseId
from discord_bot.domain.ports.crisis_case_store import CrisisCaseStore
from discord_bot.domain.ports.crisis_dm_history_reader import CrisisDmHistoryReader
from discord_bot.domain.ports.crisis_thread_gateway import CrisisThreadGateway

EXPAND_DM_HISTORY_COMMAND = "@bot ampliar-historial-dm"
CLOSE_CASE_COMMAND = "@bot cerrar-caso"
DEFAULT_SAFETY_HOLD_AFTER_CLOSE = timedelta(days=7)

__all__ = [
    "CLOSE_CASE_COMMAND",
    "DEFAULT_SAFETY_HOLD_AFTER_CLOSE",
    "EXPAND_DM_HISTORY_COMMAND",
    "CrisisEscalationCompleted",
    "CrisisEscalationFailed",
    "CrisisEscalationProtocol",
    "CrisisEscalationResult",
    "CrisisEscalationUnavailable",
]


class CrisisEscalationProtocol:
    """Create or update one teacher crisis thread per active crisis case."""

    def __init__(
        self,
        *,
        case_store: CrisisCaseStore,
        thread_gateway: CrisisThreadGateway,
        dm_history_reader: CrisisDmHistoryReader | None = None,
    ) -> None:
        self._case_store = case_store
        self._thread_gateway = thread_gateway
        self._dm_history_reader = dm_history_reader

    async def escalate(self, package: CrisisPackage) -> CrisisEscalationResult:
        case = await self._case_store.find_active_case(
            user_id=package.user_id,
            subject_id=package.subject_id,
        )
        if case is None:
            case = await self._case_store.create_active_case(package)
        package = package.with_case_id(case.case_id)

        if case.thread_ref is not None:
            update_result = await self._thread_gateway.update_thread(
                thread_ref=case.thread_ref,
                package=package,
            )
            if isinstance(update_result, CrisisThreadUpdated):
                return CrisisEscalationCompleted(thread_ref=update_result.thread_ref)
            if isinstance(update_result, CrisisThreadNotFound):
                return CrisisEscalationFailed(reason="crisis_thread_not_found")
            if isinstance(update_result, CrisisThreadDeliveryUnavailable):
                return CrisisEscalationUnavailable()
            return CrisisEscalationFailed(reason=update_result.reason)

        create_result = await self._thread_gateway.create_thread(package)
        if isinstance(create_result, CrisisThreadCreated):
            await self._case_store.save_thread_ref(
                case_id=case.case_id,
                thread_ref=create_result.thread_ref,
            )
            return CrisisEscalationCompleted(thread_ref=create_result.thread_ref)
        if isinstance(create_result, CrisisThreadDeliveryUnavailable):
            return CrisisEscalationUnavailable()
        if isinstance(create_result, CrisisThreadDeliveryFailed):
            return CrisisEscalationFailed(reason=create_result.reason)
        return CrisisEscalationFailed(reason="unexpected_crisis_thread_result")

    async def handle_thread_text_command(
        self,
        request: CrisisThreadCommandRequest,
    ) -> CrisisThreadCommandResult:
        command = request.body.strip().lower()
        if command not in (EXPAND_DM_HISTORY_COMMAND, CLOSE_CASE_COMMAND):
            return CrisisThreadCommandIgnored(reason="unsupported_crisis_thread_command")

        case = await self._case_store.find_active_case_by_thread_ref(request.thread_ref)
        if case is None:
            return CrisisThreadCommandIgnored(reason="inactive_crisis_thread")

        if command == CLOSE_CASE_COMMAND:
            safety_hold_until = request.requested_at + DEFAULT_SAFETY_HOLD_AFTER_CLOSE
            closed = await self._case_store.close_active_case(
                case_id=case.case_id,
                closed_by_user_id=request.requester_user_id,
                closed_at=request.requested_at,
                safety_hold_until=safety_hold_until,
            )
            if closed is None:
                return CrisisThreadCommandIgnored(reason="inactive_crisis_thread")
            return CrisisCaseClosed(
                case_id=closed.case_id,
                safety_hold_until=closed.safety_hold_until,
            )

        if self._dm_history_reader is None:
            await self._audit(
                request=request,
                case_id=case.case_id,
                outcome="dm_history_reader_unavailable",
                message_count=0,
            )
            return CrisisTranscriptExpansionUnavailable()

        history = await self._dm_history_reader.fetch_dm_history(
            user_id=case.user_id,
            subject_id=case.subject_id,
        )
        if isinstance(history, CrisisDmHistoryFetchUnavailable):
            await self._audit(
                request=request,
                case_id=case.case_id,
                outcome="fetch_unavailable",
                message_count=0,
            )
            return CrisisTranscriptExpansionUnavailable()
        if isinstance(history, CrisisDmHistoryFetchFailed):
            await self._audit(
                request=request,
                case_id=case.case_id,
                outcome=f"fetch_failed:{history.reason}",
                message_count=0,
            )
            return CrisisTranscriptExpansionFailed(reason=history.reason)

        expansion = CrisisTranscriptExpansion(
            case_id=case.case_id,
            subject_id=case.subject_id,
            user_id=case.user_id,
            requested_by_user_id=request.requester_user_id,
            requested_at=request.requested_at,
            messages=history.messages,
        )
        published = await self._thread_gateway.publish_transcript_expansion(
            thread_ref=request.thread_ref,
            expansion=expansion,
        )
        if isinstance(published, CrisisTranscriptExpansionPublished):
            await self._audit(
                request=request,
                case_id=case.case_id,
                outcome="published",
                message_count=published.message_count,
            )
            return published
        if isinstance(published, CrisisTranscriptExpansionPublishUnavailable):
            await self._audit(
                request=request,
                case_id=case.case_id,
                outcome="publish_unavailable",
                message_count=len(history.messages),
            )
            return CrisisTranscriptExpansionUnavailable()
        if isinstance(published, CrisisTranscriptExpansionPublishFailed):
            await self._audit(
                request=request,
                case_id=case.case_id,
                outcome=f"publish_failed:{published.reason}",
                message_count=len(history.messages),
            )
            return CrisisTranscriptExpansionFailed(reason=published.reason)
        return CrisisTranscriptExpansionFailed(reason="unexpected_transcript_publish_result")

    async def _audit(
        self,
        *,
        request: CrisisThreadCommandRequest,
        case_id: CrisisCaseId,
        outcome: str,
        message_count: int,
    ) -> None:
        await self._case_store.record_transcript_access_audit(
            CrisisTranscriptAccessAudit(
                case_id=case_id,
                requester_user_id=request.requester_user_id,
                requested_at=request.requested_at,
                outcome=outcome,
                message_count=message_count,
            ),
        )
