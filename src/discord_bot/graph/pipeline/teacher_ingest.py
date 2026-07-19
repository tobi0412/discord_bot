"""teacher_ingest pipeline — route normalized teacher update requests to A6."""

from __future__ import annotations

from discord_bot.domain.config_update import (
    ConfigUpdateConfirmationRequest,
    TeacherCommand,
    TeacherIngestRejected,
    TeacherIngestRejectionReason,
    TeacherIngestRequest,
    TeacherIngestResult,
)
from discord_bot.graph.agents.a6_curator import A6KnowledgeCurator
from discord_bot.graph.pipeline.a6_confirmation import A6ConfirmationRunner


async def teacher_ingest(
    *,
    request: TeacherIngestRequest | ConfigUpdateConfirmationRequest,
    a6: A6KnowledgeCurator,
    a6_confirmation: A6ConfirmationRunner,
) -> TeacherIngestResult:
    """Route one teacher ingest request by command; A6 revalidates authorization.

    The returned teacher_ingest_result is published only by OutboundDispatcher;
    it is not a student specialist reply and does not go through OutputPolicy.
    """
    if isinstance(request, ConfigUpdateConfirmationRequest):
        return await a6_confirmation.resume(request=request)
    if request.command is TeacherCommand.ACTUALIZAR_CATEDRA:
        return await a6_confirmation.start(request=request)
    if request.command is TeacherCommand.INCORPORAR_MATERIAL:
        return await a6.ingest_material(request=request)
    return TeacherIngestRejected(
        reason=TeacherIngestRejectionReason.UNSUPPORTED_COMMAND,
        body="Comando de cátedra no soportado.",
    )
