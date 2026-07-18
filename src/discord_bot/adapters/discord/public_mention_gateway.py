"""Discord public @mention gateway for student turns."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from typing import Protocol

from discord_bot.adapters.discord.teacher_document_extraction import (
    MAX_DOCUMENT_BYTES,
    TeacherDocumentExtractionResult,
    TeacherDocumentRejected,
    extract_teacher_document,
    is_supported_document,
)
from discord_bot.domain.models import (
    AssistanceMode,
    ChannelMetadata,
    CrisisThreadCommandRequest,
    CrisisThreadCommandResult,
    CrisisThreadRef,
    DiscordSurface,
    DmDisambiguationPending,
    GuildId,
    InputExtractionRejected,
    NeedsDisambiguation,
    OriginVisibility,
    ParticipantRole,
    Resolved,
    SubjectId,
    SubjectRegistration,
    TurnContext,
    UserId,
    ValidatedCode,
)
from discord_bot.domain.ports.dm_disambiguation_store import DmDisambiguationStore
from discord_bot.domain.ports.dm_subject_binding import DmSubjectBinding
from discord_bot.domain.ports.input_extractor import (
    InputExtractionCompleted,
    InputExtractionResult,
    InputExtractor,
    StudentCodeAttachment,
)
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.ports.subject_router import SubjectRouter, SubjectRouterRequest

DM_DISAMBIGUATION_TTL = timedelta(minutes=30)

WRONG_SURFACE_REPLY = (
    "Este bot atiende consultas de la materia solo en el canal configurado por la cátedra."
)
CODE_SUBJECT_REQUIRED_BODY = (
    "Antes de revisar código por DM necesito una materia vinculada. Usá "
    "/cambiar-materia y volvé a enviar el bloque o archivo; no guardé el código."
)


class PublicMentionTurnHandler(Protocol):
    """Callable that runs the application turn from a Discord inbound event."""

    async def __call__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> object:
        """Run the student turn for one accepted public mention."""


class CrisisThreadCommandHandler(Protocol):
    """Handler for restricted teacher crisis-thread text commands."""

    async def handle_thread_text_command(
        self,
        request: CrisisThreadCommandRequest,
    ) -> CrisisThreadCommandResult:
        """Run one crisis-thread command scoped to its active case."""


class TeacherMaterialCommandHandler(Protocol):
    """Handler for the @bot incorporar text command in the material channel."""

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
        """Ingest teacher material and return a short operator-facing note."""


class DmTransferHandler(Protocol):
    """Application entry point for explicit DM-to-public fragment transfers."""

    async def __call__(
        self,
        *,
        fragment_text: str,
        subject_id: SubjectId,
        user_id: UserId,
    ) -> str:
        """Run the traced transfer and return the DM confirmation body."""


class SubjectChoiceInterpreter(Protocol):
    """A1-assisted interpreter for DM subject choices."""

    async def interpret_subject_choice(
        self,
        *,
        message: str,
        candidates: tuple[SubjectRegistration, ...],
    ) -> SubjectId | None:
        """Return the chosen subject from a closed candidate list, or None."""


class DiscordMention(Protocol):
    """Mentioned Discord user shape used by the gateway."""

    id: object


class DiscordRole(Protocol):
    """Discord role shape used by the gateway."""

    id: object


class DiscordAuthor(Protocol):
    """Discord message author shape used by the gateway."""

    id: object
    bot: bool
    roles: Sequence[DiscordRole]


class DiscordGuild(Protocol):
    """Discord guild shape used by the gateway."""

    id: object


class DiscordTypingChannel(Protocol):
    """Discord channel shape used by the gateway."""

    id: object

    def typing(self) -> AbstractAsyncContextManager[None]:
        """Return a typing indicator context manager."""


class DiscordAttachment(Protocol):
    """Discord attachment shape used by the gateway."""

    filename: str
    size: int

    async def read(self) -> bytes:
        """Download the attachment bytes."""


class DiscordMessage(Protocol):
    """Discord message shape used by the gateway."""

    content: str
    guild: DiscordGuild | None
    channel: DiscordTypingChannel
    author: DiscordAuthor
    mentions: Sequence[DiscordMention]


def _first_attachment(message: DiscordMessage) -> DiscordAttachment | None:
    attachments: Sequence[DiscordAttachment] | None = getattr(message, "attachments", None)
    if not attachments:
        return None
    return attachments[0]


def _student_code_attachments(message: DiscordMessage) -> tuple[StudentCodeAttachment, ...]:
    attachments: Sequence[DiscordAttachment] | None = getattr(message, "attachments", None)
    if not attachments:
        return ()
    return tuple(
        StudentCodeAttachment(
            filename=attachment.filename,
            size=attachment.size,
            read=attachment.read,
        )
        for attachment in attachments
    )


async def _extract_attachment(
    attachment: DiscordAttachment,
) -> TeacherDocumentExtractionResult:
    if not is_supported_document(attachment.filename):
        return extract_teacher_document(
            filename=attachment.filename, size=attachment.size, data=None
        )
    if attachment.size > MAX_DOCUMENT_BYTES:
        return extract_teacher_document(
            filename=attachment.filename, size=attachment.size, data=None
        )
    try:
        data = await attachment.read()
    except Exception:
        data = None
    return extract_teacher_document(filename=attachment.filename, size=attachment.size, data=data)


class StudentMessageGateway:
    """Accept public @mentions and DMs, then hand sanitized turns to the application."""

    def __init__(
        self,
        *,
        subject_router: SubjectRouter,
        subject_registry: SubjectRegistry,
        turn_handler: PublicMentionTurnHandler,
        input_extractor: InputExtractor,
        dm_disambiguation_store: DmDisambiguationStore | None = None,
        dm_binding: DmSubjectBinding | None = None,
        outbound_dispatcher: OutboundDispatcher | None = None,
        subject_choice_interpreter: SubjectChoiceInterpreter | None = None,
        crisis_command_handler: CrisisThreadCommandHandler | None = None,
        teacher_material_command_handler: TeacherMaterialCommandHandler | None = None,
        dm_transfer_handler: DmTransferHandler | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._subject_router = subject_router
        self._subject_registry = subject_registry
        self._turn_handler = turn_handler
        self._dm_disambiguation_store = dm_disambiguation_store
        self._dm_binding = dm_binding
        self._outbound_dispatcher = outbound_dispatcher
        self._subject_choice_interpreter = subject_choice_interpreter
        self._crisis_command_handler = crisis_command_handler
        self._teacher_material_command_handler = teacher_material_command_handler
        self._dm_transfer_handler = dm_transfer_handler
        self._input_extractor = input_extractor
        self._now = now or (lambda: datetime.now(UTC))

    async def handle_message(self, *, message: DiscordMessage, bot_user_id: str) -> bool:
        """Run a student turn for one accepted message, returning whether it was handled."""
        if message.author.bot:
            return False

        guild = message.guild
        if guild is None:
            return await self._handle_dm(message)

        normalized_bot_user_id = str(bot_user_id)
        if not _mentions_bot(message.mentions, normalized_bot_user_id):
            return False

        guild_id = GuildId(str(guild.id))
        resolution = await self._subject_router.resolve(
            SubjectRouterRequest(
                user_id=UserId(str(message.author.id)),
                guild_id=guild_id,
            )
        )
        if not isinstance(resolution, Resolved):
            return False

        registration = await self._subject_registry.registration_for_subject(
            resolution.subject_id,
        )
        if registration is None:
            return False

        channel_id = str(message.channel.id)
        crisis_parent_id = str(registration.teacher_crisis_channel_id)
        channel_parent_id = getattr(message.channel, "parent_id", None)
        if channel_parent_id is not None and str(channel_parent_id) == crisis_parent_id:
            return await self._handle_crisis_thread_command(
                message=message,
                registration=registration,
                bot_user_id=normalized_bot_user_id,
            )

        if channel_id == str(registration.teacher_material_channel_id):
            return await self._handle_teacher_material_mention(
                message=message,
                bot_user_id=normalized_bot_user_id,
            )

        if channel_id != str(registration.student_public_channel_id):
            return await self._handle_wrong_surface_mention(
                registration=registration,
                channel_id=channel_id,
                user_id=UserId(str(message.author.id)),
            )

        sanitized_message = _strip_bot_mention(
            message.content,
            bot_user_id=normalized_bot_user_id,
        )
        student_attachments = _student_code_attachments(message)
        if sanitized_message == "" and not student_attachments:
            return False

        async with message.channel.typing():
            extraction = await self._input_extractor.extract(
                message=sanitized_message,
                attachments=student_attachments,
            )
            validated_code, input_rejection = _turn_input_fields(extraction)
            turn_context = TurnContext(
                subject_id=resolution.subject_id,
                user_id=UserId(str(message.author.id)),
                message=extraction.message,
                origin_visibility=OriginVisibility.PUBLIC,
                role=_participant_role(author=message.author, registration=registration),
                channel=ChannelMetadata(
                    discord_surface=DiscordSurface.STUDENT_PUBLIC,
                    channel_id=channel_id,
                    guild_id=guild_id,
                ),
                validated_code=validated_code,
                stm=None,
                input_rejection=input_rejection,
            )
            await self._turn_handler(
                turn_context=turn_context,
                publish_target=PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC),
                content_origin_visibility=OriginVisibility.PUBLIC,
            )
        return True

    async def _handle_crisis_thread_command(
        self,
        *,
        message: DiscordMessage,
        registration: SubjectRegistration,
        bot_user_id: str,
    ) -> bool:
        if self._crisis_command_handler is None:
            return False
        role = _participant_role(author=message.author, registration=registration)
        if role not in (ParticipantRole.TEACHER, ParticipantRole.ASSISTANT):
            return False
        stripped = _strip_bot_mention(message.content, bot_user_id=bot_user_id)
        if stripped == "":
            return False
        await self._crisis_command_handler.handle_thread_text_command(
            CrisisThreadCommandRequest(
                thread_ref=CrisisThreadRef(str(message.channel.id)),
                requester_user_id=UserId(str(message.author.id)),
                body=f"@bot {stripped}",
                requested_at=self._now(),
            )
        )
        return True

    async def _handle_wrong_surface_mention(
        self,
        *,
        registration: SubjectRegistration,
        channel_id: str,
        user_id: UserId,
    ) -> bool:
        teacher_surfaces = {
            str(registration.teacher_digest_channel_id),
            str(registration.teacher_crisis_channel_id),
        }
        if channel_id in teacher_surfaces:
            return False
        if self._outbound_dispatcher is None:
            return False
        await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=WRONG_SURFACE_REPLY,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.channel(channel_id),
                subject_id=registration.subject_id,
                user_id=user_id,
            )
        )
        return True

    async def _handle_teacher_material_mention(
        self,
        *,
        message: DiscordMessage,
        bot_user_id: str,
    ) -> bool:
        if self._teacher_material_command_handler is None:
            return False
        stripped = _strip_bot_mention(message.content, bot_user_id=bot_user_id)
        first, _, rest = stripped.partition(" ")
        if first.lower() != "incorporar":
            return False
        content = rest.strip()
        source_label: str | None = None

        attachment = _first_attachment(message)
        if attachment is not None:
            extraction = await _extract_attachment(attachment)
            if isinstance(extraction, TeacherDocumentRejected):
                await self._dispatch_channel_note(
                    body=extraction.body,
                    channel_id=str(message.channel.id),
                    user_id=UserId(str(message.author.id)),
                )
                return True
            content = extraction.text
            source_label = extraction.source_label

        guild = message.guild
        await self._teacher_material_command_handler.handle_incorporar_material(
            guild_id=str(guild.id) if guild is not None else None,
            channel_id=str(message.channel.id),
            user_id=str(message.author.id),
            role_ids=tuple(str(role.id) for role in message.author.roles),
            content=content,
            source_label=source_label,
        )
        return True

    async def _dispatch_channel_note(
        self,
        *,
        body: str,
        channel_id: str,
        user_id: UserId,
    ) -> None:
        if self._outbound_dispatcher is None:
            return
        await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.channel(channel_id),
                subject_id=None,
                user_id=user_id,
            )
        )

    async def _handle_dm(self, message: DiscordMessage) -> bool:
        if not self._dm_ready():
            return False
        assert self._dm_disambiguation_store is not None
        assert self._dm_binding is not None

        sanitized_message = message.content.strip()
        if sanitized_message == "" and not _student_code_attachments(message):
            return False

        user_id = UserId(str(message.author.id))
        async with message.channel.typing():
            pending = await self._dm_disambiguation_store.load_pending(user_id=user_id)
            if pending is not None:
                return await self._handle_pending_dm_choice(
                    message=message,
                    user_id=user_id,
                    student_reply=sanitized_message,
                    pending=pending,
                )

            bound_subject_id = await self._dm_binding.bound_subject(user_id=user_id)
            resolution = await self._subject_router.resolve(
                SubjectRouterRequest(
                    user_id=user_id,
                    bound_subject_id=bound_subject_id,
                )
            )
            if isinstance(resolution, Resolved):
                if await self._maybe_handle_dm_transfer(
                    user_id=user_id,
                    subject_id=resolution.subject_id,
                    sanitized_message=sanitized_message,
                ):
                    return True
                await self._run_dm_turn(
                    message=message,
                    user_id=user_id,
                    subject_id=resolution.subject_id,
                    sanitized_message=sanitized_message,
                )
                return True
            if isinstance(resolution, NeedsDisambiguation):
                if not resolution.eligible_subjects:
                    return await self._prompt_for_dm_subject(
                        user_id=user_id,
                        original_message=sanitized_message,
                        candidate_subject_ids=(),
                        retry=False,
                    )
                if _student_code_attachments(message) or "```" in sanitized_message:
                    await self._dispatch_pre_subject_dm(
                        user_id=user_id,
                        body=CODE_SUBJECT_REQUIRED_BODY,
                    )
                    return True
                return await self._prompt_for_dm_subject(
                    user_id=user_id,
                    original_message=sanitized_message,
                    candidate_subject_ids=resolution.eligible_subjects,
                    retry=False,
                )
        return False

    def _dm_ready(self) -> bool:
        return (
            self._dm_disambiguation_store is not None
            and self._dm_binding is not None
            and self._outbound_dispatcher is not None
            and self._subject_choice_interpreter is not None
        )

    async def _handle_pending_dm_choice(
        self,
        *,
        message: DiscordMessage,
        user_id: UserId,
        student_reply: str,
        pending: DmDisambiguationPending,
    ) -> bool:
        assert self._dm_disambiguation_store is not None
        assert self._dm_binding is not None
        assert self._subject_choice_interpreter is not None

        candidates = await self._registrations_for_subjects(pending.candidate_subject_ids)
        if not candidates:
            await self._dm_disambiguation_store.clear_pending(user_id=user_id)
            await self._dispatch_pre_subject_dm(user_id=user_id, body=_no_subject_prompt())
            return True

        choice = await self._subject_choice_interpreter.interpret_subject_choice(
            message=student_reply,
            candidates=candidates,
        )
        candidate_ids = {candidate.subject_id for candidate in candidates}
        if choice is None or choice not in candidate_ids:
            await self._dispatch_pre_subject_dm(
                user_id=user_id,
                body=_subject_prompt(candidates, retry=True),
            )
            return True

        await self._dm_disambiguation_store.clear_pending(user_id=user_id)
        await self._run_dm_turn(
            message=message,
            user_id=user_id,
            subject_id=choice,
            sanitized_message=pending.original_message,
        )
        return True

    async def _prompt_for_dm_subject(
        self,
        *,
        user_id: UserId,
        original_message: str,
        candidate_subject_ids: tuple[SubjectId, ...],
        retry: bool,
    ) -> bool:
        assert self._dm_disambiguation_store is not None

        candidates = await self._registrations_for_subjects(candidate_subject_ids)
        if not candidates:
            await self._dispatch_pre_subject_dm(user_id=user_id, body=_no_subject_prompt())
            return True

        await self._dm_disambiguation_store.save_pending(
            DmDisambiguationPending(
                user_id=user_id,
                original_message=original_message,
                candidate_subject_ids=tuple(candidate.subject_id for candidate in candidates),
                expires_at=self._now() + DM_DISAMBIGUATION_TTL,
            )
        )
        await self._dispatch_pre_subject_dm(
            user_id=user_id,
            body=_subject_prompt(candidates, retry=retry),
        )
        return True

    async def _registrations_for_subjects(
        self,
        subject_ids: tuple[SubjectId, ...],
    ) -> tuple[SubjectRegistration, ...]:
        registrations: list[SubjectRegistration] = []
        for subject_id in subject_ids:
            registration = await self._subject_registry.registration_for_subject(subject_id)
            if registration is not None:
                registrations.append(registration)
        return tuple(registrations)

    async def _dispatch_pre_subject_dm(self, *, user_id: UserId, body: str) -> None:
        assert self._outbound_dispatcher is not None

        await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.dm(),
                subject_id=None,
                user_id=user_id,
            )
        )

    async def _maybe_handle_dm_transfer(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
        sanitized_message: str,
    ) -> bool:
        if self._dm_transfer_handler is None:
            return False
        prefix, _, fragment = sanitized_message.partition(":")
        if prefix.strip().lower() != "publicar":
            return False
        confirmation = await self._dm_transfer_handler(
            fragment_text=fragment,
            subject_id=subject_id,
            user_id=user_id,
        )
        if self._outbound_dispatcher is not None:
            await self._outbound_dispatcher.dispatch(
                OutboundDispatchRequest(
                    body=confirmation,
                    assistance_mode=AssistanceMode.NORMAL,
                    publish_target=PublishTarget.dm(),
                    subject_id=subject_id,
                    user_id=user_id,
                )
            )
        return True

    async def _run_dm_turn(
        self,
        *,
        message: DiscordMessage,
        user_id: UserId,
        subject_id: SubjectId,
        sanitized_message: str,
    ) -> None:
        extraction = await self._input_extractor.extract(
            message=sanitized_message,
            attachments=_student_code_attachments(message),
        )
        validated_code, input_rejection = _turn_input_fields(extraction)
        if self._dm_binding is not None:
            # Bind (and refresh the 30-min window) on the explicit DM turn — not on the
            # publicar: transfer early-return, matching the retired open-STM refresh.
            await self._dm_binding.bind(user_id=user_id, subject_id=subject_id)
        turn_context = TurnContext(
            subject_id=subject_id,
            user_id=user_id,
            message=extraction.message,
            origin_visibility=OriginVisibility.DM,
            role=ParticipantRole.STUDENT,
            channel=ChannelMetadata(
                discord_surface=None,
                channel_id=str(message.channel.id),
                guild_id=None,
            ),
            validated_code=validated_code,
            stm=None,
            input_rejection=input_rejection,
        )
        await self._turn_handler(
            turn_context=turn_context,
            publish_target=PublishTarget.dm(),
            content_origin_visibility=OriginVisibility.DM,
        )


def _turn_input_fields(
    extraction: InputExtractionResult,
) -> tuple[ValidatedCode | None, InputExtractionRejected | None]:
    if isinstance(extraction, InputExtractionCompleted):
        return extraction.validated_code, None
    return None, extraction


def _mentions_bot(mentions: Sequence[DiscordMention], bot_user_id: str) -> bool:
    return any(str(mention.id) == bot_user_id for mention in mentions)


def _strip_bot_mention(content: str, *, bot_user_id: str) -> str:
    pattern = re.compile(rf"<@!?{re.escape(bot_user_id)}>")
    return pattern.sub("", content).strip()


def _participant_role(
    *,
    author: DiscordAuthor,
    registration: SubjectRegistration,
) -> ParticipantRole:
    role_ids = {str(role.id) for role in author.roles}
    if str(registration.teacher_role_id) in role_ids:
        return ParticipantRole.TEACHER
    if str(registration.assistant_role_id) in role_ids:
        return ParticipantRole.ASSISTANT
    if str(registration.student_role_id) in role_ids:
        return ParticipantRole.STUDENT
    return ParticipantRole.UNKNOWN


def _no_subject_prompt() -> str:
    return (
        "No encuentro una materia habilitada para tu usuario. "
        "Escribí desde el servidor de la materia o pedí que revisen tu rol."
    )


def _subject_prompt(candidates: tuple[SubjectRegistration, ...], *, retry: bool) -> str:
    lead = (
        "No pude identificar una sola materia. Elegí una de estas:"
        if retry
        else "¿Para qué materia querés usar esta conversación?"
    )
    options = "\n".join(
        f"{index}. {registration.display_name}"
        for index, registration in enumerate(candidates, start=1)
    )
    return f"{lead}\n{options}\nRespondé con el nombre o número de la materia."


PublicMentionGateway = StudentMessageGateway
