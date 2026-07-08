"""teacher_ingest pipeline — route normalized teacher update requests to A6."""

from __future__ import annotations

from discord_bot.application.agents.a6_curator import A6KnowledgeCurator
from discord_bot.domain.models import (
    ConfigUpdateConfirmationRequest,
    TeacherCommand,
    TeacherIngestRejected,
    TeacherIngestRejectionReason,
    TeacherIngestRequest,
    TeacherIngestResult,
)


async def teacher_ingest(
    *,
    request: TeacherIngestRequest | ConfigUpdateConfirmationRequest,
    a6: A6KnowledgeCurator,
) -> TeacherIngestResult:
    """Route one teacher ingest request by command; A6 revalidates authorization.

    The returned teacher_ingest_result is published only by OutboundDispatcher;
    it is not a student specialist reply and does not go through OutputPolicy.
    """
    if isinstance(request, ConfigUpdateConfirmationRequest):
        return await a6.confirm_config_update(request=request)
    if request.command is TeacherCommand.ACTUALIZAR_CATEDRA:
        return await a6.propose_config_update(request=request)
    if request.command is TeacherCommand.INCORPORAR_MATERIAL:
        return await a6.ingest_material(request=request)
    return TeacherIngestRejected(
        reason=TeacherIngestRejectionReason.UNSUPPORTED_COMMAND,
        body="Comando de cátedra no soportado.",
    )
