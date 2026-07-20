"""Internal DM message path owned by ``StudentMessageGateway``."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from discord_bot.adapters.discord.message_helpers import (
    DiscordMessage,
    PublicMentionTurnHandler,
    student_code_attachments,
    turn_input_fields,
)
from discord_bot.domain.models import (
    AssistanceMode,
    DiscordChannelId,
    OriginVisibility,
    ParticipantRole,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.dm_disambiguation_store import DmDisambiguationStore
from discord_bot.domain.ports.dm_subject_binding import DmSubjectBinding
from discord_bot.domain.ports.input_extractor import InputExtractor
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.ports.subject_router import SubjectRouter, SubjectRouterRequest
from discord_bot.domain.subject import NeedsDisambiguation, Resolved, SubjectRegistration
from discord_bot.domain.turn import ChannelMetadata, DmDisambiguationPending, TurnContext

DM_DISAMBIGUATION_TTL = timedelta(minutes=30)

CODE_SUBJECT_REQUIRED_BODY = (
    "Antes de revisar código por DM necesito una materia vinculada. Usá "
    "/cambiar-materia y volvé a enviar el bloque o archivo; no guardé el código."
)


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


class DmMessagePath:
    """DM-only handling: disambiguation → binding → optional transfer → turn."""

    def __init__(
        self,
        *,
        subject_router: SubjectRouter,
        subject_registry: SubjectRegistry,
        turn_handler: PublicMentionTurnHandler,
        input_extractor: InputExtractor,
        dm_disambiguation_store: DmDisambiguationStore,
        dm_binding: DmSubjectBinding,
        outbound_dispatcher: OutboundDispatcher,
        subject_choice_interpreter: SubjectChoiceInterpreter,
        dm_transfer_handler: DmTransferHandler | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._subject_router = subject_router
        self._subject_registry = subject_registry
        self._turn_handler = turn_handler
        self._input_extractor = input_extractor
        self._dm_disambiguation_store = dm_disambiguation_store
        self._dm_binding = dm_binding
        self._outbound_dispatcher = outbound_dispatcher
        self._subject_choice_interpreter = subject_choice_interpreter
        self._dm_transfer_handler = dm_transfer_handler
        self._now = now or (lambda: datetime.now(UTC))

    async def handle(self, message: DiscordMessage) -> bool:
        """Run the DM path for one inbound message."""
        sanitized_message = message.content.strip()
        if sanitized_message == "" and not student_code_attachments(message):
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
                if student_code_attachments(message) or "```" in sanitized_message:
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

    async def _handle_pending_dm_choice(
        self,
        *,
        message: DiscordMessage,
        user_id: UserId,
        student_reply: str,
        pending: DmDisambiguationPending,
    ) -> bool:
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
            attachments=student_code_attachments(message),
        )
        validated_code, input_rejection = turn_input_fields(extraction)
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
                channel_id=DiscordChannelId(str(message.channel.id)),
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
