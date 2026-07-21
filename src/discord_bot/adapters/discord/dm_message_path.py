"""Internal DM message path owned by ``StudentMessageGateway``."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from typing import Protocol, cast

from discord_bot.adapters.discord.dm_subject_picker import (
    SubjectPickClaim,
    build_dm_subject_select_menu,
)
from discord_bot.adapters.discord.message_helpers import (
    DiscordAuthor,
    DiscordMessage,
    DiscordTypingChannel,
    StudentTurnHandler,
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
    OutboundDeliveryOptions,
    OutboundDispatcher,
    OutboundDispatchRequest,
    OutboundSelectMenu,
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


class _NullTyping:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _PickerChannel:
    def __init__(self, channel_id: str) -> None:
        self.id: object = channel_id

    def typing(self) -> AbstractAsyncContextManager[None]:
        return _NullTyping()


class _PickerAuthor:
    def __init__(self, user_id: str) -> None:
        self.id: object = user_id
        self.bot = False
        self.roles: Sequence[object] = ()


class _PickerMessage:
    """Minimal DiscordMessage stand-in for select-driven replays (no attachments)."""

    def __init__(self, *, user_id: str, channel_id: str) -> None:
        self.content = ""
        self.guild = None
        self.channel: DiscordTypingChannel = cast(DiscordTypingChannel, _PickerChannel(channel_id))
        self.author: DiscordAuthor = cast(DiscordAuthor, _PickerAuthor(user_id))
        self.mentions: Sequence[object] = ()
        self.attachments: tuple[object, ...] = ()


class DmMessagePath:
    """DM-only handling: disambiguation → binding → optional transfer → turn."""

    def __init__(
        self,
        *,
        subject_router: SubjectRouter,
        subject_registry: SubjectRegistry,
        student_turn: StudentTurnHandler,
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
        self._student_turn = student_turn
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

    async def claim_subject_pick(
        self,
        *,
        user_id: str,
        subject_id: str,
    ) -> SubjectPickClaim | None:
        """Validate and clear a pending DM choice; caller edits then replays."""

        uid = UserId(user_id)
        pending = await self._dm_disambiguation_store.load_pending(user_id=uid)
        if pending is None:
            return None

        chosen = SubjectId(subject_id)
        if chosen not in pending.candidate_subject_ids:
            return None

        registration = await self._subject_registry.registration_for_subject(chosen)
        if registration is None:
            return None

        await self._dm_disambiguation_store.clear_pending(user_id=uid)
        return SubjectPickClaim(
            user_id=uid,
            subject_id=chosen,
            original_message=pending.original_message,
            display_name=str(registration.display_name),
        )

    async def replay_subject_pick(
        self,
        claim: SubjectPickClaim,
        *,
        channel_id: str,
    ) -> None:
        """Bind the claimed subject and replay the buffered original message."""

        message = cast(
            DiscordMessage,
            _PickerMessage(user_id=str(claim.user_id), channel_id=channel_id or "dm"),
        )
        await self._run_dm_turn(
            message=message,
            user_id=claim.user_id,
            subject_id=claim.subject_id,
            sanitized_message=claim.original_message,
        )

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
                select_menu=build_dm_subject_select_menu(candidates),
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
            select_menu=build_dm_subject_select_menu(candidates),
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

    async def _dispatch_pre_subject_dm(
        self,
        *,
        user_id: UserId,
        body: str,
        select_menu: OutboundSelectMenu | None = None,
    ) -> None:
        delivery_options = (
            None if select_menu is None else OutboundDeliveryOptions(components=select_menu)
        )
        await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.dm(),
                subject_id=None,
                user_id=user_id,
                delivery_options=delivery_options,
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
        await self._student_turn(
            turn_context=turn_context,
            publish_target=PublishTarget.dm(),
            content_origin_visibility=OriginVisibility.DM,
        )


def _no_subject_prompt() -> str:
    return (
        "No encuentro una materia habilitada para tu usuario. "
        "Escribí desde el servidor de la materia o pedí que revisen tu rol."
    )


def _subject_prompt(_candidates: tuple[SubjectRegistration, ...], *, retry: bool) -> str:
    lead = (
        "No pude identificar una sola materia. Elegí una en el menú."
        if retry
        else "¿Para qué materia querés usar esta conversación? Elegí en el menú."
    )
    return f"{lead}\nTambién podés escribir el nombre o número de la materia."
