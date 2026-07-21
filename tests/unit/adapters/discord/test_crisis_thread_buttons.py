"""Unit tests for crisis-thread Discord button custom_ids and handlers."""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Any

from discord_bot.adapters.discord.crisis_thread_buttons import (
    build_crisis_close_confirm_view,
    build_crisis_thread_view,
    encode_crisis_thread_custom_id,
    handle_crisis_thread_component,
    parse_crisis_thread_custom_id,
)
from discord_bot.domain.crisis import (
    CrisisCaseClosed,
    CrisisThreadCommandIgnored,
    CrisisThreadCommandRequest,
    CrisisTranscriptExpansionPublished,
)
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisThreadRef,
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry

SUBJECT = SubjectId("math")
NOW = datetime(2026, 7, 7, 12, 0, tzinfo=UTC)


class _FakeResponse:
    def __init__(self) -> None:
        self.done = False
        self.sent: list[dict[str, Any]] = []
        self.edited: list[dict[str, Any]] = []
        self.deferred = False

    def is_done(self) -> bool:
        return self.done

    async def send_message(self, content: str = "", **kwargs: object) -> None:
        self.done = True
        self.sent.append({"content": content, **kwargs})

    async def edit_message(self, **kwargs: object) -> None:
        self.done = True
        self.edited.append(dict(kwargs))

    async def defer(self, **kwargs: object) -> None:
        self.done = True
        self.deferred = True
        self.defer_kwargs = kwargs


class _FakeFollowup:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, content: str = "", **kwargs: object) -> None:
        self.sent.append({"content": content, **kwargs})


class _FakeRole:
    def __init__(self, role_id: int) -> None:
        self.id = role_id


class _FakeUser:
    def __init__(self, user_id: int, role_ids: tuple[int, ...] = ()) -> None:
        self.id = user_id
        self.roles = [_FakeRole(role_id) for role_id in role_ids]


class _FakeInteraction:
    def __init__(
        self,
        *,
        custom_id: str,
        user: _FakeUser,
        channel_id: int = 9001,
        guild_id: int = 9001,
    ) -> None:
        self.data = {"custom_id": custom_id}
        self.user = user
        self.channel_id = channel_id
        self.guild_id = guild_id
        self.response = _FakeResponse()
        self.followup = _FakeFollowup()
        self.edited_original: list[dict[str, Any]] = []

    async def edit_original_response(self, **kwargs: object) -> None:
        self.edited_original.append(dict(kwargs))


class _FakeCrisisEscalation:
    def __init__(self, result: object) -> None:
        self.result = result
        self.requests: list[CrisisThreadCommandRequest] = []

    async def handle_thread_text_command(
        self,
        request: CrisisThreadCommandRequest,
    ) -> object:
        self.requests.append(request)
        return self.result


def _registration() -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SUBJECT,
        display_name=SubjectDisplayName("Math"),
        guild_id=GuildId("9001"),
        student_public_channel_id=DiscordChannelId("1001"),
        teacher_material_channel_id=DiscordChannelId("1002"),
        teacher_digest_channel_id=DiscordChannelId("1003"),
        teacher_crisis_channel_id=DiscordChannelId("1004"),
        student_role_id=DiscordRoleId("2001"),
        teacher_role_id=DiscordRoleId("2002"),
        assistant_role_id=DiscordRoleId("2003"),
        course_timezone="UTC",
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )


def test_encode_parse_round_trip() -> None:
    custom_id = encode_crisis_thread_custom_id(case_id="case-1", action="expand")
    parsed = parse_crisis_thread_custom_id(custom_id)
    assert parsed is not None
    assert parsed.case_id == "case-1"
    assert parsed.action == "expand"


def test_parse_rejects_unknown_action() -> None:
    assert parse_crisis_thread_custom_id("crisis:v1:case-1:nope") is None
    assert parse_crisis_thread_custom_id("a6cfg:v1:x") is None


def test_view_has_expand_and_close_buttons() -> None:
    view = build_crisis_thread_view(case_id="case-1")
    labels = [item.label for item in view.children]  # type: ignore[attr-defined]
    custom_ids = [item.custom_id for item in view.children]  # type: ignore[attr-defined]
    assert labels == ["Ampliar historial DM", "Cerrar caso"]
    assert custom_ids == [
        "crisis:v1:case-1:expand",
        "crisis:v1:case-1:close",
    ]


def test_close_confirm_view_labels() -> None:
    view = build_crisis_close_confirm_view(case_id="case-1")
    labels = [item.label for item in view.children]  # type: ignore[attr-defined]
    assert labels == ["Confirmar", "Cancelar"]


async def test_expand_button_invokes_protocol_for_staff() -> None:
    escalation = _FakeCrisisEscalation(CrisisTranscriptExpansionPublished(message_count=3))
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    interaction = _FakeInteraction(
        custom_id="crisis:v1:case-1:expand",
        user=_FakeUser(7, role_ids=(2002,)),
    )

    handled = await handle_crisis_thread_component(
        interaction,  # type: ignore[arg-type]
        subject_registry=registry,
        crisis_escalation=escalation,  # type: ignore[arg-type]
        now=lambda: NOW,
    )

    assert handled is True
    assert len(escalation.requests) == 1
    request = escalation.requests[0]
    assert request.body == "@bot ampliar-historial-dm"
    assert request.thread_ref == CrisisThreadRef("9001")
    assert request.expected_case_id == CrisisCaseId("case-1")
    assert request.requester_user_id == UserId("7")
    assert interaction.followup.sent[0]["content"] == "Solicitud enviada."


async def test_close_button_shows_confirm_without_closing() -> None:
    escalation = _FakeCrisisEscalation(
        CrisisCaseClosed(case_id=CrisisCaseId("case-1"), safety_hold_until=NOW)
    )
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    interaction = _FakeInteraction(
        custom_id="crisis:v1:case-1:close",
        user=_FakeUser(7, role_ids=(2002,)),
    )

    handled = await handle_crisis_thread_component(
        interaction,  # type: ignore[arg-type]
        subject_registry=registry,
        crisis_escalation=escalation,  # type: ignore[arg-type]
        now=lambda: NOW,
    )

    assert handled is True
    assert escalation.requests == []
    assert interaction.response.sent[0]["content"] == "¿Cerrar el caso?"
    assert interaction.response.sent[0]["ephemeral"] is True


async def test_close_confirm_closes_case() -> None:
    escalation = _FakeCrisisEscalation(
        CrisisCaseClosed(case_id=CrisisCaseId("case-1"), safety_hold_until=NOW)
    )
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    interaction = _FakeInteraction(
        custom_id="crisis:v1:case-1:close-confirm",
        user=_FakeUser(7, role_ids=(2003,)),
    )

    handled = await handle_crisis_thread_component(
        interaction,  # type: ignore[arg-type]
        subject_registry=registry,
        crisis_escalation=escalation,  # type: ignore[arg-type]
        now=lambda: NOW,
    )

    assert handled is True
    assert escalation.requests[0].body == "@bot cerrar-caso"
    assert interaction.edited_original[0]["content"] == "Caso cerrado."
    assert interaction.edited_original[0]["view"] is None


async def test_close_cancel_does_not_invoke_protocol() -> None:
    escalation = _FakeCrisisEscalation(
        CrisisCaseClosed(case_id=CrisisCaseId("case-1"), safety_hold_until=NOW)
    )
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    interaction = _FakeInteraction(
        custom_id="crisis:v1:case-1:close-cancel",
        user=_FakeUser(7, role_ids=(2002,)),
    )

    handled = await handle_crisis_thread_component(
        interaction,  # type: ignore[arg-type]
        subject_registry=registry,
        crisis_escalation=escalation,  # type: ignore[arg-type]
        now=lambda: NOW,
    )

    assert handled is True
    assert escalation.requests == []
    assert interaction.response.edited[0]["content"] == "Cancelado."


async def test_non_staff_is_rejected() -> None:
    escalation = _FakeCrisisEscalation(CrisisTranscriptExpansionPublished(message_count=1))
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    interaction = _FakeInteraction(
        custom_id="crisis:v1:case-1:expand",
        user=_FakeUser(7, role_ids=(2001,)),
    )

    handled = await handle_crisis_thread_component(
        interaction,  # type: ignore[arg-type]
        subject_registry=registry,
        crisis_escalation=escalation,  # type: ignore[arg-type]
        now=lambda: NOW,
    )

    assert handled is True
    assert escalation.requests == []
    assert "permiso" in interaction.response.sent[0]["content"]


async def test_inactive_case_returns_ephemeral_notice() -> None:
    escalation = _FakeCrisisEscalation(CrisisThreadCommandIgnored(reason="inactive_crisis_thread"))
    registry = InMemorySubjectRegistry(registrations={SUBJECT: _registration()})
    interaction = _FakeInteraction(
        custom_id="crisis:v1:case-1:expand",
        user=_FakeUser(7, role_ids=(2002,)),
    )

    handled = await handle_crisis_thread_component(
        interaction,  # type: ignore[arg-type]
        subject_registry=registry,
        crisis_escalation=escalation,  # type: ignore[arg-type]
        now=lambda: NOW,
    )

    assert handled is True
    assert "ya no está activo" in interaction.followup.sent[0]["content"]
