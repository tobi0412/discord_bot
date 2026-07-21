"""Discord teacher command gateway — slash/text commands into teacher_ingest."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from discord_bot.adapters.discord._membership import participant_role, surface_for_channel
from discord_bot.adapters.discord.config_draft_buttons import (
    TeacherConfigEphemeralReply,
    parse_config_field_csv,
    preview_fields_from_proposals,
)
from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigUpdateConfirmationRequest,
    ConfigUpdateConfirmed,
    ConfigUpdateDraftCreated,
    ConfigUpdateDraftFieldStatus,
    TeacherCommand,
    TeacherIngestRequest,
    TeacherIngestResult,
)
from discord_bot.domain.models import (
    AssistanceMode,
    ConfigUpdateDraftId,
    DiscordSurface,
    GuildId,
    ParticipantRole,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.digest_builder import DigestBuilder
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDeliveryOptions,
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry

_RequestBuilder = Callable[
    [SubjectId, ParticipantRole, DiscordSurface],
    TeacherIngestRequest | ConfigUpdateConfirmationRequest,
]

UNREGISTERED_GUILD_REPLY = (
    "Este servidor no está registrado para ninguna materia; no puedo procesar el comando."
)


def wrong_channel_reply(*, teacher_material_channel_id: str) -> str:
    """Controlled reply when a teacher command is used outside the material channel."""

    return (
        "Este comando solo funciona en el canal de material registrado para la "
        f"cátedra. Usá <#{teacher_material_channel_id}>."
    )


INVALID_FIELDS_REPLY = (
    "No reconozco esos campos. Usá una lista separada por comas entre: "
    "dates, rules, modality, active_evaluables."
)
RESULT_PUBLISHED_REPLY = "Listo: publiqué el resultado en el canal de material."
RESULT_DELIVERY_FAILED_REPLY = (
    "Procesé el comando pero no pude publicar el resultado en el canal. Reintentá."
)
UNAUTHORIZED_DIGEST_REPLY = "Solo docentes o ayudantes pueden pedir el resumen de feedback."
DIGEST_PUBLISHED_REPLY = "Listo: publiqué el resumen en el canal de digest."
DIGEST_UNAVAILABLE_REPLY = "No pude generar el resumen de feedback en este momento. Reintentá."


class TeacherIngestHandler(Protocol):
    """Application entry point for normalized teacher ingest requests."""

    async def __call__(
        self,
        request: TeacherIngestRequest | ConfigUpdateConfirmationRequest,
    ) -> TeacherIngestResult:
        """Run teacher_ingest for one normalized request."""


@dataclass(frozen=True, slots=True)
class _ResolvedTeacherContext:
    subject_id: SubjectId
    role: ParticipantRole
    surface: DiscordSurface


class TeacherCommandGateway:
    """Validate Discord teacher commands and route them into teacher_ingest."""

    def __init__(
        self,
        *,
        subject_registry: SubjectRegistry,
        ingest_handler: TeacherIngestHandler,
        outbound_dispatcher: OutboundDispatcher,
        feedback_digest_builder: DigestBuilder | None = None,
    ) -> None:
        self._subject_registry = subject_registry
        self._ingest_handler = ingest_handler
        self._outbound_dispatcher = outbound_dispatcher
        self._feedback_digest_builder = feedback_digest_builder

    async def handle_digest_feedback(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        user_id: str,
        role_ids: Sequence[str],
    ) -> str:
        if self._feedback_digest_builder is None:
            return DIGEST_UNAVAILABLE_REPLY
        if guild_id is None:
            return UNREGISTERED_GUILD_REPLY
        subject_id = await self._subject_registry.subject_for_guild(GuildId(guild_id))
        if subject_id is None:
            return UNREGISTERED_GUILD_REPLY
        registration = await self._subject_registry.registration_for_subject(subject_id)
        if registration is None:
            return UNREGISTERED_GUILD_REPLY

        surface = surface_for_channel(channel_id=channel_id, registration=registration)
        if surface not in (DiscordSurface.TEACHER_MATERIAL, DiscordSurface.TEACHER_DIGEST):
            return wrong_channel_reply(
                teacher_material_channel_id=str(registration.teacher_material_channel_id),
            )
        role = participant_role(role_ids=role_ids, registration=registration)
        if role not in (ParticipantRole.TEACHER, ParticipantRole.ASSISTANT):
            return UNAUTHORIZED_DIGEST_REPLY

        payload = await self._feedback_digest_builder.build(subject_id=subject_id)
        dispatch = await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=payload.body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.surface(DiscordSurface.TEACHER_DIGEST),
                subject_id=subject_id,
                user_id=UserId(user_id),
                delivery_options=OutboundDeliveryOptions(embed=payload.embed),
            )
        )
        if isinstance(dispatch, OutboundDispatchDelivered):
            return DIGEST_PUBLISHED_REPLY
        return RESULT_DELIVERY_FAILED_REPLY

    async def handle_actualizar_catedra(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        user_id: str,
        role_ids: Sequence[str],
        text: str,
    ) -> TeacherConfigEphemeralReply:
        resolved = await self._resolve_teacher_material_context(
            guild_id=guild_id,
            channel_id=channel_id,
            role_ids=role_ids,
        )
        if isinstance(resolved, str):
            return TeacherConfigEphemeralReply(body=resolved)
        request = TeacherIngestRequest(
            subject_id=resolved.subject_id,
            user_id=UserId(user_id),
            role=resolved.role,
            surface=resolved.surface,
            command=TeacherCommand.ACTUALIZAR_CATEDRA,
            text=text,
        )
        result = await self._ingest_handler(request)
        return _ephemeral_from_ingest(result)

    async def handle_incorporar_material(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        user_id: str,
        role_ids: Sequence[str],
        content: str,
        source_label: str | None,
    ) -> str:
        return await self._handle_teacher_request(
            guild_id=guild_id,
            channel_id=channel_id,
            builder=lambda subject_id, role, surface: TeacherIngestRequest(
                subject_id=subject_id,
                user_id=UserId(user_id),
                role=role,
                surface=surface,
                command=TeacherCommand.INCORPORAR_MATERIAL,
                text=content,
                source_label=source_label,
            ),
            role_ids=role_ids,
        )

    async def confirm_config_fields(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        user_id: str,
        role_ids: Sequence[str],
        draft_id: str,
        fields: tuple[ConfigStoreField, ...],
    ) -> TeacherConfigEphemeralReply:
        """Confirm selected draft fields (button path); ephemeral only."""

        resolved = await self._resolve_teacher_material_context(
            guild_id=guild_id,
            channel_id=channel_id,
            role_ids=role_ids,
        )
        if isinstance(resolved, str):
            return TeacherConfigEphemeralReply(body=resolved)
        request = ConfigUpdateConfirmationRequest(
            subject_id=resolved.subject_id,
            user_id=UserId(user_id),
            role=resolved.role,
            surface=resolved.surface,
            draft_id=ConfigUpdateDraftId(draft_id.strip()),
            fields=fields,
        )
        result = await self._ingest_handler(request)
        reply = _ephemeral_from_ingest(result)
        if reply.pending_fields:
            return TeacherConfigEphemeralReply(
                body=reply.body,
                draft_id=draft_id.strip(),
                subject_id=str(resolved.subject_id),
                pending_fields=reply.pending_fields,
                preview_fields=reply.preview_fields,
                stale_fields=reply.stale_fields,
            )
        return reply

    async def handle_confirmar_catedra(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        user_id: str,
        role_ids: Sequence[str],
        draft_id: str,
        fields_raw: str,
    ) -> TeacherConfigEphemeralReply:
        """Internal/test confirmation path; slash registration removed in v2."""

        fields = parse_config_field_csv(fields_raw)
        if fields is None:
            return TeacherConfigEphemeralReply(body=INVALID_FIELDS_REPLY)
        return await self.confirm_config_fields(
            guild_id=guild_id,
            channel_id=channel_id,
            user_id=user_id,
            role_ids=role_ids,
            draft_id=draft_id,
            fields=fields,
        )

    async def _handle_teacher_request(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        role_ids: Sequence[str],
        builder: _RequestBuilder,
    ) -> str:
        resolved = await self._resolve_teacher_material_context(
            guild_id=guild_id,
            channel_id=channel_id,
            role_ids=role_ids,
        )
        if isinstance(resolved, str):
            return resolved
        request = builder(resolved.subject_id, resolved.role, resolved.surface)
        result = await self._ingest_handler(request)
        return await self._publish_result(
            body=result.body,
            subject_id=resolved.subject_id,
            user_id=request.user_id,
        )

    async def _resolve_teacher_material_context(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        role_ids: Sequence[str],
    ) -> _ResolvedTeacherContext | str:
        if guild_id is None:
            return UNREGISTERED_GUILD_REPLY
        subject_id = await self._subject_registry.subject_for_guild(GuildId(guild_id))
        if subject_id is None:
            return UNREGISTERED_GUILD_REPLY
        registration = await self._subject_registry.registration_for_subject(subject_id)
        if registration is None:
            return UNREGISTERED_GUILD_REPLY

        surface = surface_for_channel(channel_id=channel_id, registration=registration)
        if surface is not DiscordSurface.TEACHER_MATERIAL:
            return wrong_channel_reply(
                teacher_material_channel_id=str(registration.teacher_material_channel_id),
            )

        role = participant_role(role_ids=role_ids, registration=registration)
        return _ResolvedTeacherContext(subject_id=subject_id, role=role, surface=surface)

    async def _publish_result(
        self,
        *,
        body: str,
        subject_id: SubjectId,
        user_id: UserId,
    ) -> str:
        dispatch = await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.surface(DiscordSurface.TEACHER_MATERIAL),
                subject_id=subject_id,
                user_id=user_id,
            )
        )
        if isinstance(dispatch, OutboundDispatchDelivered):
            return RESULT_PUBLISHED_REPLY
        return RESULT_DELIVERY_FAILED_REPLY


def _ephemeral_from_ingest(result: TeacherIngestResult) -> TeacherConfigEphemeralReply:
    if isinstance(result, ConfigUpdateDraftCreated):
        pending = tuple(
            field.field
            for field in result.draft.fields
            if field.status is ConfigUpdateDraftFieldStatus.PENDING
        )
        return TeacherConfigEphemeralReply(
            body=result.body,
            draft_id=str(result.draft.draft_id),
            subject_id=str(result.draft.subject_id),
            pending_fields=pending,
            preview_fields=preview_fields_from_proposals(result.proposals),
        )
    if isinstance(result, ConfigUpdateConfirmed):
        return TeacherConfigEphemeralReply(
            body=result.body,
            draft_id=None,
            subject_id=None,
            pending_fields=result.pending,
            stale_fields=result.stale,
        )
    return TeacherConfigEphemeralReply(body=result.body)
