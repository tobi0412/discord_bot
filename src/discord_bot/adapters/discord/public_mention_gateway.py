"""Discord public @mention gateway for student turns."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Protocol

import discord

from discord_bot.adapters.discord._membership import participant_role
from discord_bot.adapters.discord.dm_message_path import DmMessagePath
from discord_bot.adapters.discord.dm_subject_picker import handle_dm_subject_component
from discord_bot.adapters.discord.message_helpers import (
    DiscordMessage,
    StudentTurnHandler,
    first_attachment,
    mentions_bot,
    strip_bot_mention,
    student_code_attachments,
    turn_input_fields,
)
from discord_bot.adapters.discord.teacher_document_extraction import (
    TeacherDocumentRejected,
    extract_from_attachment,
    merge_teacher_text_sources,
)
from discord_bot.domain.crisis import (
    CrisisThreadCommandRequest,
    CrisisThreadCommandResult,
)
from discord_bot.domain.models import (
    AssistanceMode,
    CrisisThreadRef,
    DiscordChannelId,
    DiscordSurface,
    GuildId,
    OriginVisibility,
    ParticipantRole,
    UserId,
)
from discord_bot.domain.ports.input_extractor import InputExtractor
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.ports.subject_router import SubjectRouter, SubjectRouterRequest
from discord_bot.domain.subject import Resolved, SubjectRegistration
from discord_bot.domain.turn import ChannelMetadata, TurnContext


def wrong_surface_reply(*, student_public_channel_id: str) -> str:
    """Controlled reply when a student mentions the bot outside the public channel."""

    return (
        "Este bot atiende consultas de la materia solo en el canal configurado "
        f"por la cátedra. Usá <#{student_public_channel_id}>."
    )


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


class StudentMessageGateway:
    """Accept public @mentions and DMs, then hand sanitized turns to the application."""

    def __init__(
        self,
        *,
        subject_router: SubjectRouter,
        subject_registry: SubjectRegistry,
        student_turn: StudentTurnHandler,
        input_extractor: InputExtractor,
        outbound_dispatcher: OutboundDispatcher | None = None,
        crisis_command_handler: CrisisThreadCommandHandler | None = None,
        teacher_material_command_handler: TeacherMaterialCommandHandler | None = None,
        dm_message_path: DmMessagePath | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._subject_router = subject_router
        self._subject_registry = subject_registry
        self._student_turn = student_turn
        self._outbound_dispatcher = outbound_dispatcher
        self._crisis_command_handler = crisis_command_handler
        self._teacher_material_command_handler = teacher_material_command_handler
        self._dm_message_path = dm_message_path
        self._input_extractor = input_extractor
        self._now = now or (lambda: datetime.now(UTC))

    async def handle_component_interaction(self, interaction: discord.Interaction) -> bool:
        """Route DM subject-picker selects. True if handled."""

        if self._dm_message_path is None:
            return False
        return await handle_dm_subject_component(
            interaction,
            completer=self._dm_message_path,
        )

    async def handle_message(self, *, message: DiscordMessage, bot_user_id: str) -> bool:
        """Run a student turn for one accepted message, returning whether it was handled."""
        if message.author.bot:
            return False

        guild = message.guild
        if guild is None:
            if self._dm_message_path is None:
                return False
            return await self._dm_message_path.handle(message)

        normalized_bot_user_id = str(bot_user_id)
        if not mentions_bot(message.mentions, normalized_bot_user_id):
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

        channel_id = DiscordChannelId(str(message.channel.id))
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

        role = participant_role(
            role_ids=tuple(str(role.id) for role in message.author.roles),
            registration=registration,
        )
        if role != ParticipantRole.STUDENT:
            return False

        sanitized_message = strip_bot_mention(
            message.content,
            bot_user_id=normalized_bot_user_id,
        )
        student_attachments = student_code_attachments(message)
        if sanitized_message == "" and not student_attachments:
            return False

        async with message.channel.typing():
            extraction = await self._input_extractor.extract(
                message=sanitized_message,
                attachments=student_attachments,
            )
            validated_code, input_rejection = turn_input_fields(extraction)
            turn_context = TurnContext(
                subject_id=resolution.subject_id,
                user_id=UserId(str(message.author.id)),
                message=extraction.message,
                origin_visibility=OriginVisibility.PUBLIC,
                role=role,
                channel=ChannelMetadata(
                    discord_surface=DiscordSurface.STUDENT_PUBLIC,
                    channel_id=channel_id,
                    guild_id=guild_id,
                ),
                validated_code=validated_code,
                stm=None,
                input_rejection=input_rejection,
                inbound_message_id=str(message.id),
            )
            await self._student_turn(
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
        role = participant_role(
            role_ids=tuple(str(role.id) for role in message.author.roles),
            registration=registration,
        )
        if role not in (ParticipantRole.TEACHER, ParticipantRole.ASSISTANT):
            return False
        stripped = strip_bot_mention(message.content, bot_user_id=bot_user_id)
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
                body=wrong_surface_reply(
                    student_public_channel_id=str(registration.student_public_channel_id),
                ),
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
        stripped = strip_bot_mention(message.content, bot_user_id=bot_user_id)
        first, _, rest = stripped.partition(" ")
        if first.lower() != "incorporar":
            return False
        inline_text = rest.strip()
        content = inline_text
        source_label: str | None = None

        attachment = first_attachment(message)
        if attachment is not None:
            extraction = await extract_from_attachment(attachment)
            if isinstance(extraction, TeacherDocumentRejected):
                await self._dispatch_channel_note(
                    body=extraction.body,
                    channel_id=str(message.channel.id),
                    user_id=UserId(str(message.author.id)),
                )
                return True
            content = merge_teacher_text_sources(
                inline_text=inline_text,
                extracted_text=extraction.text,
            )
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


PublicMentionGateway = StudentMessageGateway
