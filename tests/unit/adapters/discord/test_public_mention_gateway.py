"""Unit tests for the public @mention Discord gateway."""

from __future__ import annotations

from datetime import UTC, datetime, time

from tests.fakes.chat_model import FakeToolCallingChatModel
from tests.fakes.crisis_escalation import FakeCrisisEscalation
from tests.fakes.discord_membership import FakeDiscordMembershipReader
from tests.fakes.dm_disambiguation_store import FakeDmDisambiguationStore
from tests.fakes.dm_subject_binding import FakeDmSubjectBinding
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.subject_registry import make_subject_registration

from discord_bot.adapters.discord._membership import participant_role
from discord_bot.adapters.discord.dm_message_path import CODE_SUBJECT_REQUIRED_BODY, DmMessagePath
from discord_bot.adapters.discord.public_mention_gateway import (
    PublicMentionGateway,
    wrong_surface_reply,
)
from discord_bot.application.subject_provisioning import SubjectProvisioningService
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    DiscordSurface,
    GuildId,
    OriginVisibility,
    ParticipantRole,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.subject import (
    GuildProvisioningResult,
    GuildSubjectInfrastructure,
    SubjectRegistration,
)
from discord_bot.domain.turn import (
    DmDisambiguationPending,
    InputExtractionRejectionReason,
    TurnContext,
    ValidatedCode,
)
from discord_bot.graph.agents.a1_coordinator import A1Coordinator
from discord_bot.infrastructure.dm_subject_candidate_resolver import (
    RegistryBackedDmSubjectCandidateResolver,
)
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry
from discord_bot.infrastructure.in_memory_subject_router import InMemorySubjectRouter
from discord_bot.infrastructure.input_extractor import CurrentMessageInputExtractor

FUTURE = datetime(2026, 7, 3, 12, 30, tzinfo=UTC)


async def test_valid_public_mention_builds_context_and_invokes_turn_handler() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert message.channel.typing_entries == 1
    assert len(handler.calls) == 1
    call = handler.calls[0]
    assert call.turn_context == TurnContext(
        subject_id=SubjectId("math"),
        user_id=call.turn_context.user_id,
        message="¿cuándo es el parcial?",
        origin_visibility=OriginVisibility.PUBLIC,
        role=ParticipantRole.STUDENT,
        channel=call.turn_context.channel,
        validated_code=None,
        stm=None,
        inbound_message_id="msg-1",
    )
    assert str(call.turn_context.user_id) == "42"
    assert call.turn_context.channel.guild_id == GuildId("guild-1")
    assert call.turn_context.channel.channel_id == "100"
    assert call.turn_context.channel.discord_surface == DiscordSurface.STUDENT_PUBLIC
    assert call.publish_target == PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC)
    assert call.content_origin_visibility == OriginVisibility.PUBLIC
    assert call.turn_context.inbound_message_id == "msg-1"


async def test_public_mention_extracts_fenced_code_into_turn_context() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999> ¿Por qué falla?\n```python\nprint('hola')\n```",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls[0].turn_context.message == (
        "¿Por qué falla?\n[código validado del mensaje actual]"
    )
    assert handler.calls[0].turn_context.validated_code == ValidatedCode(text="print('hola')")


async def test_public_mention_accepts_a_supported_attachment_without_text() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999>",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )
    message.attachments = (FakeAttachment(filename="exercise.py", size=8, data=b"x = 1\n"),)

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls[0].turn_context.message == "[código validado del mensaje actual]"
    assert handler.calls[0].turn_context.validated_code == ValidatedCode(text="x = 1")


async def test_gateway_ignores_bot_authored_messages() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        author_bot=True,
        mention_ids=("999",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is False
    assert handler.calls == []
    assert message.channel.typing_entries == 0


async def test_gateway_ignores_messages_without_bot_mention() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=(),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is False
    assert handler.calls == []
    assert message.channel.typing_entries == 0


async def test_gateway_ignores_unregistered_guilds_and_wrong_channels() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    unregistered = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="other-guild",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )
    wrong_channel = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="999999",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )

    assert await gateway.handle_message(message=unregistered, bot_user_id="999") is False
    assert await gateway.handle_message(message=wrong_channel, bot_user_id="999") is False

    assert handler.calls == []
    assert unregistered.channel.typing_entries == 0
    assert wrong_channel.channel.typing_entries == 0


async def test_gateway_ignores_empty_message_after_stripping_bot_mention() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@!999>",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is False
    assert handler.calls == []
    assert message.channel.typing_entries == 0


async def test_gateway_resolves_participant_role_with_configured_precedence() -> None:
    registration = _registration()
    assert (
        participant_role(role_ids=("student-role",), registration=registration)
        == ParticipantRole.STUDENT
    )
    assert (
        participant_role(
            role_ids=("assistant-role", "student-role"),
            registration=registration,
        )
        == ParticipantRole.ASSISTANT
    )
    assert (
        participant_role(
            role_ids=("teacher-role", "assistant-role", "student-role"),
            registration=registration,
        )
        == ParticipantRole.TEACHER
    )
    assert (
        participant_role(role_ids=("unknown-role",), registration=registration)
        == ParticipantRole.UNKNOWN
    )


async def test_student_role_mention_invokes_turn_with_student_participant() -> None:
    assert await _role_for(role_ids=("student-role",)) == ParticipantRole.STUDENT


async def test_dm_with_one_eligible_subject_invokes_turn_handler_as_dm() -> None:
    handler = RecordingTurnHandler()
    gateway, _, _, _ = _dm_gateway(handler=handler, subjects=(SubjectId("algebra"),))
    message = FakeMessage(
        content="Necesito ayuda con límites",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert message.channel.typing_entries == 1
    assert len(handler.calls) == 1
    call = handler.calls[0]
    assert call.turn_context.subject_id == SubjectId("algebra")
    assert call.turn_context.message == "Necesito ayuda con límites"
    assert call.turn_context.origin_visibility == OriginVisibility.DM
    assert call.publish_target == PublishTarget.dm()
    assert call.content_origin_visibility == OriginVisibility.DM


async def test_dm_ingress_stamps_dm_origin_and_dm_publish_target() -> None:
    """Privacy floor: DM ingress never builds a public publish target or origin."""
    handler = RecordingTurnHandler()
    gateway, dispatcher, _, _ = _dm_gateway(handler=handler, subjects=(SubjectId("algebra"),))
    message = FakeMessage(
        content="duda privada sobre el parcial",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    call = handler.calls[0]
    assert call.turn_context.origin_visibility is OriginVisibility.DM
    assert call.content_origin_visibility is OriginVisibility.DM
    assert call.publish_target == PublishTarget.dm()
    assert call.publish_target.discord_surface is None
    assert dispatcher.publishes == []


async def test_dm_ignored_when_dm_message_path_not_wired() -> None:
    """Same as today's `_dm_ready()` false: no DM collaborator ⇒ ignore DMs."""
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="hola desde DM",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is False
    assert handler.calls == []
    assert message.channel.typing_entries == 0


async def test_dm_transfer_goes_through_handler_and_confirmation_stays_on_dm() -> None:
    """Adapter wiring: publicar: uses the transfer handler; gateway only DMs confirmation."""
    handler = RecordingTurnHandler()
    transfer = RecordingDmTransferHandler()
    gateway, dispatcher, _, _ = _dm_gateway(
        handler=handler,
        subjects=(SubjectId("algebra"),),
        dm_transfer_handler=transfer,
    )
    message = FakeMessage(
        content="publicar: armamos grupo el jueves",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls == []
    assert len(transfer.calls) == 1
    assert transfer.calls[0]["fragment"] == " armamos grupo el jueves"
    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].publish_target == PublishTarget.dm()
    assert dispatcher.publishes[0].publish_target.discord_surface is None


async def test_dm_publicar_without_transfer_handler_stays_on_dm_turn() -> None:
    """Without transfer wiring, publicar: is a normal DM turn — not a public publish."""
    handler = RecordingTurnHandler()
    gateway, dispatcher, _, _ = _dm_gateway(handler=handler, subjects=(SubjectId("algebra"),))
    message = FakeMessage(
        content="publicar: este texto no debe salir al canal por el gateway",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert len(handler.calls) == 1
    call = handler.calls[0]
    assert call.turn_context.origin_visibility is OriginVisibility.DM
    assert call.content_origin_visibility is OriginVisibility.DM
    assert call.publish_target == PublishTarget.dm()
    assert dispatcher.publishes == []


async def test_dm_with_zero_eligible_subjects_sends_minimal_prompt_only() -> None:
    handler = RecordingTurnHandler()
    gateway, dispatcher, pending_store, _ = _dm_gateway(handler=handler, subjects=())
    message = FakeMessage(
        content="hola",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls == []
    assert await pending_store.load_pending(user_id=message.user_id) is None
    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].subject_id is None
    assert dispatcher.publishes[0].publish_target == PublishTarget.dm()
    assert "No encuentro una materia" in dispatcher.publishes[0].body


async def test_dm_code_with_zero_eligible_subjects_does_not_suggest_switching() -> None:
    handler = RecordingTurnHandler()
    gateway, dispatcher, pending_store, _ = _dm_gateway(handler=handler, subjects=())
    message = FakeMessage(
        content="",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )
    message.attachments = (FakeAttachment(filename="private.py", size=8, data=b"x = 1\n"),)

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls == []
    assert await pending_store.load_pending(user_id=message.user_id) is None
    assert "No encuentro una materia" in dispatcher.publishes[-1].body
    assert "/cambiar-materia" not in dispatcher.publishes[-1].body


async def test_dm_with_multiple_subjects_prompts_and_stores_original_message() -> None:
    handler = RecordingTurnHandler()
    gateway, dispatcher, pending_store, _ = _dm_gateway(
        handler=handler,
        subjects=(SubjectId("algebra"), SubjectId("structures")),
    )
    message = FakeMessage(
        content="¿Me ayudás con este ejercicio?",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls == []
    pending = await pending_store.load_pending(user_id=message.user_id)
    assert pending is not None
    assert pending.original_message == "¿Me ayudás con este ejercicio?"
    assert pending.candidate_subject_ids == (SubjectId("algebra"), SubjectId("structures"))
    assert "Elegí en el menú" in dispatcher.publishes[0].body
    assert "También podés escribir" in dispatcher.publishes[0].body
    delivery = dispatcher.publishes[0].delivery_options
    assert delivery is not None
    assert delivery.components is not None
    assert {option.value for option in delivery.components.options} == {
        "algebra",
        "structures",
    }
    assert {option.label for option in delivery.components.options} == {
        "Algebra",
        "Estructuras de Datos",
    }


async def test_ambiguous_dm_code_is_not_persisted_before_subject_selection() -> None:
    handler = RecordingTurnHandler()
    gateway, dispatcher, pending_store, _ = _dm_gateway(
        handler=handler,
        subjects=(SubjectId("algebra"), SubjectId("structures")),
    )
    message = FakeMessage(
        content="¿Podés revisar el adjunto?",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )
    message.attachments = (FakeAttachment(filename="private.py", size=12, data=b"secret = 1\n"),)

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls == []
    assert await pending_store.load_pending(user_id=message.user_id) is None
    assert dispatcher.publishes[-1].body == CODE_SUBJECT_REQUIRED_BODY
    assert "secret" not in dispatcher.publishes[-1].body


async def test_dm_pending_natural_language_choice_binds_and_replays_original_question() -> None:
    handler = RecordingTurnHandler()
    gateway, _, pending_store, dm_binding = _dm_gateway(
        handler=handler,
        subjects=(SubjectId("algebra"), SubjectId("structures")),
    )
    user_id = UserId("42")
    await pending_store.save_pending(
        DmDisambiguationPending(
            user_id=user_id,
            original_message="¿Me ayudás con este ejercicio?",
            candidate_subject_ids=(SubjectId("algebra"), SubjectId("structures")),
            expires_at=FUTURE,
        )
    )
    message = FakeMessage(
        content="la de estructuras",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert await pending_store.load_pending(user_id=user_id) is None
    assert await dm_binding.bound_subject(user_id=user_id) == SubjectId("structures")
    assert len(handler.calls) == 1
    assert handler.calls[0].turn_context.subject_id == SubjectId("structures")
    assert handler.calls[0].turn_context.message == "¿Me ayudás con este ejercicio?"


async def test_dm_pending_ambiguous_choice_reprompts_and_keeps_original_question() -> None:
    handler = RecordingTurnHandler()
    gateway, dispatcher, pending_store, _ = _dm_gateway(
        handler=handler,
        subjects=(SubjectId("algebra"), SubjectId("structures")),
    )
    user_id = UserId("42")
    await pending_store.save_pending(
        DmDisambiguationPending(
            user_id=user_id,
            original_message="¿Me ayudás con este ejercicio?",
            candidate_subject_ids=(SubjectId("algebra"), SubjectId("structures")),
            expires_at=FUTURE,
        )
    )
    message = FakeMessage(
        content="esa",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls == []
    pending = await pending_store.load_pending(user_id=user_id)
    assert pending is not None
    assert pending.original_message == "¿Me ayudás con este ejercicio?"
    assert "No pude identificar" in dispatcher.publishes[0].body
    delivery = dispatcher.publishes[0].delivery_options
    assert delivery is not None
    assert delivery.components is not None
    assert len(delivery.components.options) == 2


async def test_dm_subject_select_binds_and_replays_original_question() -> None:
    handler = RecordingTurnHandler()
    gateway, _, pending_store, dm_binding = _dm_gateway(
        handler=handler,
        subjects=(SubjectId("algebra"), SubjectId("structures")),
    )
    user_id = UserId("42")
    await pending_store.save_pending(
        DmDisambiguationPending(
            user_id=user_id,
            original_message="¿Me ayudás con este ejercicio?",
            candidate_subject_ids=(SubjectId("algebra"), SubjectId("structures")),
            expires_at=FUTURE,
        )
    )

    class _Response:
        def __init__(self) -> None:
            self.done = False
            self.edits: list[dict[str, object]] = []

        def is_done(self) -> bool:
            return self.done

        async def edit_message(self, **kwargs: object) -> None:
            self.done = True
            self.edits.append(kwargs)

    class _User:
        id = 42

    class _Interaction:
        def __init__(self) -> None:
            self.data = {"custom_id": "dmsub:v1", "values": ["structures"]}
            self.user = _User()
            self.channel_id = 99
            self.response = _Response()

    interaction = _Interaction()
    handled = await gateway.handle_component_interaction(interaction)  # type: ignore[arg-type]

    assert handled is True
    assert await pending_store.load_pending(user_id=user_id) is None
    assert await dm_binding.bound_subject(user_id=user_id) == SubjectId("structures")
    assert len(handler.calls) == 1
    assert handler.calls[0].turn_context.subject_id == SubjectId("structures")
    assert handler.calls[0].turn_context.message == "¿Me ayudás con este ejercicio?"
    assert interaction.response.edits == [
        {"content": "Listo: seguimos con **Estructuras de Datos**.", "view": None}
    ]


async def _role_for(
    *,
    role_ids: tuple[str, ...],
) -> ParticipantRole:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=role_ids,
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    return handler.calls[0].turn_context.role


def _gateway(*, handler: RecordingTurnHandler) -> PublicMentionGateway:
    registry = InMemorySubjectRegistry(
        registrations={SubjectId("math"): _registration()},
    )
    router = InMemorySubjectRouter(
        registry,
        dm_candidate_resolver=NoDmCandidates(),
    )
    return PublicMentionGateway(
        subject_router=router,
        subject_registry=registry,
        student_turn=handler,
        input_extractor=CurrentMessageInputExtractor(),
    )


def _dm_gateway(
    *,
    handler: RecordingTurnHandler,
    subjects: tuple[SubjectId, ...],
    dm_transfer_handler: RecordingDmTransferHandler | None = None,
) -> tuple[
    PublicMentionGateway,
    FakeOutboundDispatcher,
    FakeDmDisambiguationStore,
    FakeDmSubjectBinding,
]:
    registrations = {
        SubjectId("algebra"): make_subject_registration(
            subject_id=SubjectId("algebra"),
            guild_id=GuildId("guild-algebra"),
            display_name=SubjectDisplayName("Algebra"),
        ),
        SubjectId("structures"): make_subject_registration(
            subject_id=SubjectId("structures"),
            guild_id=GuildId("guild-structures"),
            display_name=SubjectDisplayName("Estructuras de Datos"),
        ),
    }
    selected = {subject_id: registrations[subject_id] for subject_id in subjects}
    registry = InMemorySubjectRegistry(registrations=selected)
    membership = FakeDiscordMembershipReader()
    for registration in selected.values():
        membership.grant_role(
            user_id=UserId("42"),
            guild_id=registration.guild_id,
            role_id=registration.student_role_id,
        )
    router = InMemorySubjectRouter(
        registry,
        dm_candidate_resolver=RegistryBackedDmSubjectCandidateResolver(
            subject_registry=registry,
            membership_reader=membership,
        ),
    )
    dispatcher = FakeOutboundDispatcher()
    pending_store = FakeDmDisambiguationStore(now=lambda: datetime(2026, 7, 3, 12, 0, tzinfo=UTC))
    dm_binding = FakeDmSubjectBinding()

    def now() -> datetime:
        return datetime(2026, 7, 3, 12, 0, tzinfo=UTC)

    turn_handler = handler
    input_extractor = CurrentMessageInputExtractor()
    dm_message_path = DmMessagePath(
        subject_router=router,
        subject_registry=registry,
        student_turn=turn_handler,
        input_extractor=input_extractor,
        dm_disambiguation_store=pending_store,
        dm_binding=dm_binding,
        outbound_dispatcher=dispatcher,
        subject_choice_interpreter=A1Coordinator(FakeToolCallingChatModel([])),
        dm_transfer_handler=dm_transfer_handler,
        now=now,
    )
    gateway = PublicMentionGateway(
        subject_router=router,
        subject_registry=registry,
        student_turn=turn_handler,
        outbound_dispatcher=dispatcher,
        dm_message_path=dm_message_path,
        input_extractor=input_extractor,
        now=now,
    )
    return gateway, dispatcher, pending_store, dm_binding


def _crisis_gateway(
    *,
    handler: RecordingTurnHandler,
    crisis_escalation: FakeCrisisEscalation,
) -> PublicMentionGateway:
    registry = InMemorySubjectRegistry(
        registrations={SubjectId("math"): _registration()},
    )
    router = InMemorySubjectRouter(
        registry,
        dm_candidate_resolver=NoDmCandidates(),
    )
    return PublicMentionGateway(
        subject_router=router,
        subject_registry=registry,
        student_turn=handler,
        input_extractor=CurrentMessageInputExtractor(),
        crisis_command_handler=crisis_escalation,
        now=lambda: FUTURE,
    )


async def test_teacher_crisis_thread_command_routes_to_crisis_handler() -> None:
    handler = RecordingTurnHandler()
    escalation = FakeCrisisEscalation()
    gateway = _crisis_gateway(handler=handler, crisis_escalation=escalation)
    message = FakeMessage(
        content="<@99> ampliar-historial-dm",
        guild_id="guild-1",
        channel_id="555",
        channel_parent_id="103",
        author_id="teacher-7",
        mention_ids=("99",),
        role_ids=("teacher-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is True
    assert handler.calls == []
    assert len(escalation.thread_commands) == 1
    request = escalation.thread_commands[0]
    assert str(request.thread_ref) == "555"
    assert str(request.requester_user_id) == "teacher-7"
    assert request.body == "@bot ampliar-historial-dm"
    assert request.requested_at == FUTURE


async def test_student_in_crisis_thread_is_ignored() -> None:
    handler = RecordingTurnHandler()
    escalation = FakeCrisisEscalation()
    gateway = _crisis_gateway(handler=handler, crisis_escalation=escalation)
    message = FakeMessage(
        content="<@99> ampliar-historial-dm",
        guild_id="guild-1",
        channel_id="555",
        channel_parent_id="103",
        author_id="student-1",
        mention_ids=("99",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is False
    assert escalation.thread_commands == []
    assert handler.calls == []


async def test_non_student_mention_in_student_channel_is_ignored() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("999",),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is False
    assert handler.calls == []
    assert message.channel.typing_entries == 0


async def test_teacher_mention_in_student_channel_is_ignored() -> None:
    handler = RecordingTurnHandler()
    gateway = _gateway(handler=handler)
    message = FakeMessage(
        content="<@999> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="100",
        author_id="7",
        mention_ids=("999",),
        role_ids=("teacher-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is False
    assert handler.calls == []
    assert message.channel.typing_entries == 0


async def test_thread_outside_crisis_channel_does_not_reach_crisis_handler() -> None:
    handler = RecordingTurnHandler()
    escalation = FakeCrisisEscalation()
    gateway = _crisis_gateway(handler=handler, crisis_escalation=escalation)
    message = FakeMessage(
        content="<@99> ampliar-historial-dm",
        guild_id="guild-1",
        channel_id="555",
        channel_parent_id="101",
        author_id="teacher-7",
        mention_ids=("99",),
        role_ids=("teacher-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is False
    assert escalation.thread_commands == []


class RecordingMaterialHandler:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def handle_incorporar_material(
        self,
        *,
        guild_id: str | None,
        channel_id: str,
        user_id: str,
        role_ids: object,
        content: str,
        source_label: str | None,
    ) -> str:
        self.calls.append(
            {
                "guild_id": guild_id,
                "channel_id": channel_id,
                "user_id": user_id,
                "content": content,
                "source_label": source_label,
            }
        )
        return "ok"


def _material_gateway(
    *, handler: RecordingTurnHandler, material_handler: RecordingMaterialHandler
) -> PublicMentionGateway:
    registry = InMemorySubjectRegistry(
        registrations={SubjectId("math"): _registration()},
    )
    router = InMemorySubjectRouter(
        registry,
        dm_candidate_resolver=NoDmCandidates(),
    )
    return PublicMentionGateway(
        subject_router=router,
        subject_registry=registry,
        student_turn=handler,
        input_extractor=CurrentMessageInputExtractor(),
        teacher_material_command_handler=material_handler,
    )


async def test_bot_incorporar_mention_in_material_channel_routes_to_handler() -> None:
    handler = RecordingTurnHandler()
    material_handler = RecordingMaterialHandler()
    gateway = _material_gateway(handler=handler, material_handler=material_handler)
    message = FakeMessage(
        content="<@99> incorporar Apunte de límites con ejemplos.",
        guild_id="guild-1",
        channel_id="101",
        author_id="teacher-7",
        mention_ids=("99",),
        role_ids=("teacher-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is True
    assert handler.calls == []
    assert material_handler.calls == [
        {
            "guild_id": "guild-1",
            "channel_id": "101",
            "user_id": "teacher-7",
            "content": "Apunte de límites con ejemplos.",
            "source_label": None,
        }
    ]


class FakeAttachment:
    def __init__(self, *, filename: str, size: int, data: bytes) -> None:
        self.filename = filename
        self.size = size
        self._data = data

    async def read(self) -> bytes:
        return self._data


async def test_bot_incorporar_with_text_attachment_extracts_document() -> None:
    handler = RecordingTurnHandler()
    material_handler = RecordingMaterialHandler()
    gateway = _material_gateway(handler=handler, material_handler=material_handler)
    message = FakeMessage(
        content="<@99> incorporar",
        guild_id="guild-1",
        channel_id="101",
        author_id="teacher-7",
        mention_ids=("99",),
        role_ids=("teacher-role",),
    )
    message.attachments = (
        FakeAttachment(
            filename="apunte.md",
            size=32,
            data="# Límites\r\nDefinición formal.".encode(),
        ),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is True
    assert material_handler.calls == [
        {
            "guild_id": "guild-1",
            "channel_id": "101",
            "user_id": "teacher-7",
            "content": "# Límites\nDefinición formal.",
            "source_label": "apunte.md",
        }
    ]


async def test_bot_incorporar_merges_inline_text_with_attachment() -> None:
    handler = RecordingTurnHandler()
    material_handler = RecordingMaterialHandler()
    gateway = _material_gateway(handler=handler, material_handler=material_handler)
    message = FakeMessage(
        content="<@99> incorporar Nota docente",
        guild_id="guild-1",
        channel_id="101",
        author_id="teacher-7",
        mention_ids=("99",),
        role_ids=("teacher-role",),
    )
    message.attachments = (
        FakeAttachment(
            filename="apunte.txt",
            size=12,
            data=b"Texto del archivo",
        ),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is True
    assert material_handler.calls == [
        {
            "guild_id": "guild-1",
            "channel_id": "101",
            "user_id": "teacher-7",
            "content": "Nota docente\n\nTexto del archivo",
            "source_label": "apunte.txt",
        }
    ]


async def test_bot_incorporar_with_unsupported_attachment_is_rejected_without_ingest() -> None:
    handler = RecordingTurnHandler()
    material_handler = RecordingMaterialHandler()
    registry = InMemorySubjectRegistry(
        registrations={SubjectId("math"): _registration()},
    )
    router = InMemorySubjectRouter(registry, dm_candidate_resolver=NoDmCandidates())
    dispatcher = FakeOutboundDispatcher()
    gateway = PublicMentionGateway(
        subject_router=router,
        subject_registry=registry,
        student_turn=handler,
        input_extractor=CurrentMessageInputExtractor(),
        outbound_dispatcher=dispatcher,
        teacher_material_command_handler=material_handler,
    )
    message = FakeMessage(
        content="<@99> incorporar",
        guild_id="guild-1",
        channel_id="101",
        author_id="teacher-7",
        mention_ids=("99",),
        role_ids=("teacher-role",),
    )
    message.attachments = (FakeAttachment(filename="clase.pptx", size=64, data=b"PK"),)

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is True
    assert material_handler.calls == []
    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].publish_target.channel_id == "101"
    assert ".pdf" in dispatcher.publishes[0].body


async def test_material_channel_mention_without_incorporar_keyword_is_ignored() -> None:
    handler = RecordingTurnHandler()
    material_handler = RecordingMaterialHandler()
    gateway = _material_gateway(handler=handler, material_handler=material_handler)
    message = FakeMessage(
        content="<@99> hola, ¿cómo va?",
        guild_id="guild-1",
        channel_id="101",
        author_id="teacher-7",
        mention_ids=("99",),
        role_ids=("teacher-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is False
    assert material_handler.calls == []
    assert handler.calls == []


def _surface_gateway(
    *, handler: RecordingTurnHandler
) -> tuple[PublicMentionGateway, FakeOutboundDispatcher]:
    registry = InMemorySubjectRegistry(
        registrations={SubjectId("math"): _registration()},
    )
    router = InMemorySubjectRouter(
        registry,
        dm_candidate_resolver=NoDmCandidates(),
    )
    dispatcher = FakeOutboundDispatcher()
    gateway = PublicMentionGateway(
        subject_router=router,
        subject_registry=registry,
        student_turn=handler,
        outbound_dispatcher=dispatcher,
        input_extractor=CurrentMessageInputExtractor(),
    )
    return gateway, dispatcher


async def test_invalid_public_code_attachment_enters_turn_as_safe_rejection() -> None:
    handler = RecordingTurnHandler()
    gateway, dispatcher = _surface_gateway(handler=handler)
    message = FakeMessage(
        content="<@99> ¿Podés revisar esta captura?",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("99",),
        role_ids=("student-role",),
    )
    message.attachments = (FakeAttachment(filename="captura.png", size=8, data=b"not-code"),)

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is True
    assert dispatcher.publishes == []
    assert len(handler.calls) == 1
    context = handler.calls[0].turn_context
    assert context.validated_code is None
    assert context.input_rejection is not None
    assert context.input_rejection.reason is InputExtractionRejectionReason.UNSUPPORTED_TYPE
    assert "archivos de texto/código compatibles" in context.input_rejection.body


async def test_wrong_channel_mention_gets_controlled_reply_without_student_turn() -> None:
    handler = RecordingTurnHandler()
    gateway, dispatcher = _surface_gateway(handler=handler)
    message = FakeMessage(
        content="<@99> ¿cuándo es el parcial?",
        guild_id="guild-1",
        channel_id="999",
        author_id="42",
        mention_ids=("99",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is True
    assert handler.calls == []
    assert len(dispatcher.publishes) == 1
    publish = dispatcher.publishes[0]
    assert publish.body == wrong_surface_reply(student_public_channel_id="100")
    assert "<#100>" in publish.body
    assert publish.publish_target.channel_id == "999"
    assert publish.publish_target.discord_surface is None


async def test_teacher_digest_and_crisis_channel_mentions_stay_silent() -> None:
    handler = RecordingTurnHandler()
    gateway, dispatcher = _surface_gateway(handler=handler)
    for channel_id in ("102", "103"):
        message = FakeMessage(
            content="<@99> hola",
            guild_id="guild-1",
            channel_id=channel_id,
            author_id="42",
            mention_ids=("99",),
            role_ids=("teacher-role",),
        )

        handled = await gateway.handle_message(message=message, bot_user_id="99")

        assert handled is False

    assert dispatcher.publishes == []
    assert handler.calls == []


async def test_unregistered_guild_mention_stays_silent_with_dispatcher() -> None:
    handler = RecordingTurnHandler()
    gateway, dispatcher = _surface_gateway(handler=handler)
    message = FakeMessage(
        content="<@99> hola",
        guild_id="guild-desconocido",
        channel_id="999",
        author_id="42",
        mention_ids=("99",),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is False
    assert dispatcher.publishes == []


async def test_public_mention_routes_after_dynamic_subject_provisioning() -> None:
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeProvisioningGateway(
            GuildSubjectInfrastructure(
                guild_id=GuildId("guild-1"),
                guild_name="Sistemas Multiagente",
                student_public_channel_id=DiscordChannelId("100"),
                teacher_material_channel_id=DiscordChannelId("101"),
                teacher_digest_channel_id=DiscordChannelId("102"),
                teacher_crisis_channel_id=DiscordChannelId("103"),
                student_role_id=DiscordRoleId("student-role"),
                teacher_role_id=DiscordRoleId("teacher-role"),
                assistant_role_id=DiscordRoleId("assistant-role"),
            )
        ),
        outbound_dispatcher=FakeOutboundDispatcher(),
    )
    await service.provision_guild(guild_id=GuildId("guild-1"))
    handler = RecordingTurnHandler()
    gateway = PublicMentionGateway(
        subject_router=InMemorySubjectRouter(registry, dm_candidate_resolver=NoDmCandidates()),
        subject_registry=registry,
        student_turn=handler,
        input_extractor=CurrentMessageInputExtractor(),
    )
    message = FakeMessage(
        content="<@99> hola",
        guild_id="guild-1",
        channel_id="100",
        author_id="42",
        mention_ids=("99",),
        role_ids=("student-role",),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="99")

    assert handled is True
    assert len(handler.calls) == 1
    assert handler.calls[0].turn_context.subject_id == SubjectId("sistemas-multiagente")


def _registration() -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SubjectId("math"),
        display_name=SubjectDisplayName("Math"),
        guild_id=GuildId("guild-1"),
        student_public_channel_id=DiscordChannelId("100"),
        teacher_material_channel_id=DiscordChannelId("101"),
        teacher_digest_channel_id=DiscordChannelId("102"),
        teacher_crisis_channel_id=DiscordChannelId("103"),
        student_role_id=DiscordRoleId("student-role"),
        teacher_role_id=DiscordRoleId("teacher-role"),
        assistant_role_id=DiscordRoleId("assistant-role"),
        course_timezone="America/Argentina/Buenos_Aires",
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )


class NoDmCandidates:
    async def eligible_subjects(self, user_id: object) -> tuple[SubjectId, ...]:
        return ()


class FakeProvisioningGateway:
    def __init__(self, result: GuildProvisioningResult) -> None:
        self._result = result

    async def provision_guild(self, guild_id: GuildId) -> GuildProvisioningResult:
        del guild_id
        return self._result


class RecordingTurnHandler:
    def __init__(self) -> None:
        self.calls: list[TurnHandlerCall] = []

    async def __call__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> None:
        self.calls.append(
            TurnHandlerCall(
                turn_context=turn_context,
                publish_target=publish_target,
                content_origin_visibility=content_origin_visibility,
            )
        )


class TurnHandlerCall:
    def __init__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> None:
        self.turn_context = turn_context
        self.publish_target = publish_target
        self.content_origin_visibility = content_origin_visibility


class FakeMessage:
    def __init__(
        self,
        *,
        content: str,
        guild_id: str | None,
        channel_id: str,
        author_id: str,
        mention_ids: tuple[str, ...],
        role_ids: tuple[str, ...],
        author_bot: bool = False,
        channel_parent_id: str | None = None,
        message_id: str = "msg-1",
    ) -> None:
        self.id = message_id
        self.content = content
        self.guild = FakeGuild(guild_id) if guild_id is not None else None
        self.channel = FakeChannel(channel_id, parent_id=channel_parent_id)
        self.author = FakeAuthor(author_id, bot=author_bot, role_ids=role_ids)
        self.mentions = tuple(FakeMention(user_id) for user_id in mention_ids)

    @property
    def user_id(self) -> UserId:
        return UserId(str(self.author.id))


class FakeGuild:
    def __init__(self, guild_id: str) -> None:
        self.id = guild_id


class FakeChannel:
    def __init__(self, channel_id: str, *, parent_id: str | None = None) -> None:
        self.id = channel_id
        self.typing_entries = 0
        if parent_id is not None:
            self.parent_id = parent_id

    def typing(self) -> FakeTyping:
        return FakeTyping(self)


class FakeTyping:
    def __init__(self, channel: FakeChannel) -> None:
        self._channel = channel

    async def __aenter__(self) -> None:
        self._channel.typing_entries += 1

    async def __aexit__(
        self,
        exc_type: object,
        exc: object,
        traceback: object,
    ) -> None:
        return None


class FakeAuthor:
    def __init__(self, author_id: str, *, bot: bool, role_ids: tuple[str, ...]) -> None:
        self.id = author_id
        self.bot = bot
        self.roles = tuple(FakeRole(role_id) for role_id in role_ids)


class FakeMention:
    def __init__(self, user_id: str) -> None:
        self.id = user_id


class FakeRole:
    def __init__(self, role_id: str) -> None:
        self.id = role_id


class RecordingDmTransferHandler:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def __call__(
        self,
        *,
        fragment_text: str,
        subject_id: SubjectId,
        user_id: UserId,
    ) -> str:
        self.calls.append({"fragment": fragment_text, "subject_id": subject_id, "user_id": user_id})
        return "confirmación de prueba"


async def test_dm_publicar_command_routes_to_transfer_handler() -> None:
    handler = RecordingTurnHandler()
    transfer = RecordingDmTransferHandler()
    gateway, dispatcher, _, _ = _dm_gateway(
        handler=handler,
        subjects=(SubjectId("algebra"),),
        dm_transfer_handler=transfer,
    )
    message = FakeMessage(
        content="Publicar: armamos grupo de estudio el jueves",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls == []
    assert len(transfer.calls) == 1
    assert transfer.calls[0]["fragment"] == " armamos grupo de estudio el jueves"
    assert str(transfer.calls[0]["subject_id"]) == "algebra"
    assert dispatcher.publishes[-1].body == "confirmación de prueba"


async def test_dm_without_publicar_prefix_runs_normal_turn() -> None:
    handler = RecordingTurnHandler()
    transfer = RecordingDmTransferHandler()
    gateway, _, _, _ = _dm_gateway(
        handler=handler,
        subjects=(SubjectId("algebra"),),
        dm_transfer_handler=transfer,
    )
    message = FakeMessage(
        content="quiero publicar algo mañana en el blog",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert transfer.calls == []
    assert len(handler.calls) == 1


async def test_dm_extracts_textual_code_attachment_into_turn_context() -> None:
    handler = RecordingTurnHandler()
    gateway, _, _, _ = _dm_gateway(handler=handler, subjects=(SubjectId("algebra"),))
    message = FakeMessage(
        content="¿Por qué no compila?",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )
    message.attachments = (
        FakeAttachment(filename="exercise.java", size=24, data=b"class Exercise { }\n"),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls[0].turn_context.message == (
        "¿Por qué no compila?\n[código validado del mensaje actual]"
    )
    assert handler.calls[0].turn_context.validated_code == ValidatedCode(text="class Exercise { }")


async def test_dm_extracts_fenced_code_into_turn_context() -> None:
    handler = RecordingTurnHandler()
    gateway, _, _, _ = _dm_gateway(handler=handler, subjects=(SubjectId("algebra"),))
    message = FakeMessage(
        content="¿Por qué falla?\n```python\nprint(missing_name)\n```",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls[0].turn_context.message == (
        "¿Por qué falla?\n[código validado del mensaje actual]"
    )
    assert handler.calls[0].turn_context.validated_code == ValidatedCode(text="print(missing_name)")


async def test_dm_accepts_a_supported_attachment_without_text() -> None:
    handler = RecordingTurnHandler()
    gateway, _, _, _ = _dm_gateway(handler=handler, subjects=(SubjectId("algebra"),))
    message = FakeMessage(
        content="",
        guild_id=None,
        channel_id="dm-1",
        author_id="42",
        mention_ids=(),
        role_ids=(),
    )
    message.attachments = (FakeAttachment(filename="query.sql", size=10, data=b"SELECT 1;\n"),)

    handled = await gateway.handle_message(message=message, bot_user_id="999")

    assert handled is True
    assert handler.calls[0].turn_context.message == "[código validado del mensaje actual]"
    assert handler.calls[0].turn_context.validated_code == ValidatedCode(text="SELECT 1;")
