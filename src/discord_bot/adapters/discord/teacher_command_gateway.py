"""Discord teacher command gateway — slash/text commands into teacher_ingest."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from discord_bot.domain.models import (
    AssistanceMode,
    ConfigStoreField,
    ConfigUpdateConfirmationRequest,
    ConfigUpdateDraftId,
    DiscordSurface,
    GuildId,
    ParticipantRole,
    SubjectId,
    SubjectRegistration,
    TeacherCommand,
    TeacherIngestRequest,
    TeacherIngestResult,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import (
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
WRONG_CHANNEL_REPLY = (
    "Este comando solo funciona en el canal de material registrado para la cátedra."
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


class FeedbackDigestBuilder(Protocol):
    """Builds the anonymized feedback digest body for one subject."""

    async def build(self, *, subject_id: SubjectId) -> str:
        """Return the teacher-facing digest body."""


class TeacherCommandGateway:
    """Validate Discord teacher commands and route them into teacher_ingest."""

    def __init__(
        self,
        *,
        subject_registry: SubjectRegistry,
        ingest_handler: TeacherIngestHandler,
        outbound_dispatcher: OutboundDispatcher,
        feedback_digest_builder: FeedbackDigestBuilder | None = None,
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

        surface = _surface_for_channel(channel_id=channel_id, registration=registration)
        if surface not in (DiscordSurface.TEACHER_MATERIAL, DiscordSurface.TEACHER_DIGEST):
            return WRONG_CHANNEL_REPLY
        role = _participant_role(role_ids=role_ids, registration=registration)
        if role not in (ParticipantRole.TEACHER, ParticipantRole.ASSISTANT):
            return UNAUTHORIZED_DIGEST_REPLY

        body = await self._feedback_digest_builder.build(subject_id=subject_id)
        dispatch = await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.surface(DiscordSurface.TEACHER_DIGEST),
                subject_id=subject_id,
                user_id=UserId(user_id),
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
    ) -> str:
        return await self._handle_teacher_request(
            guild_id=guild_id,
            channel_id=channel_id,
            builder=lambda subject_id, role, surface: TeacherIngestRequest(
                subject_id=subject_id,
                user_id=UserId(user_id),
                role=role,
                surface=surface,
                command=TeacherCommand.ACTUALIZAR_CATEDRA,
                text=text,
            ),
            role_ids=role_ids,
        )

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

    async def handle_confirmar_catedra(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        user_id: str,
        role_ids: Sequence[str],
        draft_id: str,
        fields_raw: str,
    ) -> str:
        fields = _parse_fields(fields_raw)
        if fields is None:
            return INVALID_FIELDS_REPLY
        return await self._handle_teacher_request(
            guild_id=guild_id,
            channel_id=channel_id,
            builder=lambda subject_id, role, surface: ConfigUpdateConfirmationRequest(
                subject_id=subject_id,
                user_id=UserId(user_id),
                role=role,
                surface=surface,
                draft_id=ConfigUpdateDraftId(draft_id.strip()),
                fields=fields,
            ),
            role_ids=role_ids,
        )

    async def _handle_teacher_request(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        role_ids: Sequence[str],
        builder: _RequestBuilder,
    ) -> str:
        if guild_id is None:
            return UNREGISTERED_GUILD_REPLY
        subject_id = await self._subject_registry.subject_for_guild(GuildId(guild_id))
        if subject_id is None:
            return UNREGISTERED_GUILD_REPLY
        registration = await self._subject_registry.registration_for_subject(subject_id)
        if registration is None:
            return UNREGISTERED_GUILD_REPLY

        surface = _surface_for_channel(channel_id=channel_id, registration=registration)
        if surface is not DiscordSurface.TEACHER_MATERIAL:
            return WRONG_CHANNEL_REPLY

        role = _participant_role(role_ids=role_ids, registration=registration)
        request = builder(subject_id, role, surface)
        result = await self._ingest_handler(request)
        return await self._publish_result(
            body=result.body,
            subject_id=subject_id,
            user_id=request.user_id,
        )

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


def _parse_fields(fields_raw: str) -> tuple[ConfigStoreField, ...] | None:
    names = [part.strip() for part in fields_raw.split(",") if part.strip()]
    if not names:
        return None
    fields: list[ConfigStoreField] = []
    for name in names:
        try:
            fields.append(ConfigStoreField(name))
        except ValueError:
            return None
    return tuple(fields)


def _surface_for_channel(
    *,
    channel_id: str,
    registration: SubjectRegistration,
) -> DiscordSurface | None:
    mapping = {
        str(registration.student_public_channel_id): DiscordSurface.STUDENT_PUBLIC,
        str(registration.teacher_material_channel_id): DiscordSurface.TEACHER_MATERIAL,
        str(registration.teacher_digest_channel_id): DiscordSurface.TEACHER_DIGEST,
        str(registration.teacher_crisis_channel_id): DiscordSurface.TEACHER_CRISIS,
    }
    return mapping.get(str(channel_id))


def _participant_role(
    *,
    role_ids: Sequence[str],
    registration: SubjectRegistration,
) -> ParticipantRole:
    normalized = {str(role_id) for role_id in role_ids}
    if str(registration.teacher_role_id) in normalized:
        return ParticipantRole.TEACHER
    if str(registration.assistant_role_id) in normalized:
        return ParticipantRole.ASSISTANT
    if str(registration.student_role_id) in normalized:
        return ParticipantRole.STUDENT
    return ParticipantRole.UNKNOWN
