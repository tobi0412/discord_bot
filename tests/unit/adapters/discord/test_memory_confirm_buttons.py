"""Unit tests for destructive student-memory confirm buttons."""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Any

from tests.fakes.follow_up import FakeFollowUpStore
from tests.fakes.slash_command_ingress import make_slash_command_ingress
from tests.fakes.student_memory_admin import FakeStudentMemoryAdmin

from discord_bot.adapters.discord.memory_confirm_buttons import (
    ACTION_BORRAR,
    ACTION_PERFIL,
    CANCELLED_REPLY,
    UNAUTHORIZED_REPLY,
    build_memory_confirm_view,
    encode_memory_confirm_custom_id,
    handle_memory_confirm_component,
    parse_memory_confirm_custom_id,
)
from discord_bot.adapters.discord.slash_command_ingress import (
    MEMORY_CLEARED_REPLY,
    PROFILE_RESET_REPLY,
)
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.domain.turn import StmSnapshot
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry

SUBJECT = SubjectId("math")
USER = UserId("42")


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


class _FakeFollowup:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, content: str = "", **kwargs: object) -> None:
        self.sent.append({"content": content, **kwargs})


class _FakeInteraction:
    def __init__(
        self,
        *,
        custom_id: str,
        user_id: int = 42,
        guild_id: int | None = 9001,
    ) -> None:
        self.data = {"custom_id": custom_id}
        self.user = type("User", (), {"id": user_id})()
        self.guild_id = guild_id
        self.response = _FakeResponse()
        self.followup = _FakeFollowup()
        self._edited_original: list[dict[str, Any]] = []

    async def edit_original_response(self, **kwargs: object) -> None:
        self._edited_original.append(dict(kwargs))


def _registration() -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SUBJECT,
        display_name=SubjectDisplayName("Math"),
        guild_id=GuildId("9001"),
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


def test_encode_parse_round_trip() -> None:
    custom_id = encode_memory_confirm_custom_id(
        action=ACTION_BORRAR,
        step="confirm",
        guild_id="9001",
        user_id="42",
    )
    parsed = parse_memory_confirm_custom_id(custom_id)
    assert parsed is not None
    assert parsed.action == ACTION_BORRAR
    assert parsed.step == "confirm"
    assert parsed.guild_id == "9001"
    assert parsed.user_id == "42"


def test_confirm_view_has_danger_and_cancel_buttons() -> None:
    view = build_memory_confirm_view(action=ACTION_BORRAR, guild_id="9001", user_id="42")
    labels = [item.label for item in view.children]
    assert labels == ["Borrar", "Cancelar"]


async def test_cancel_is_noop_and_edits_prompt() -> None:
    admin = FakeStudentMemoryAdmin()
    admin.snapshots[(USER, SUBJECT)] = StmSnapshot(
        subject_id=SUBJECT,
        active_intent="limites",
        last_turn_at=datetime(2026, 7, 8, 12, 0, tzinfo=UTC),
        confidence=0.8,
        active_specialist=None,
    )
    ingress = make_slash_command_ingress(
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        memory_admin=admin,
    )
    interaction = _FakeInteraction(
        custom_id=encode_memory_confirm_custom_id(
            action=ACTION_BORRAR,
            step="cancel",
            guild_id="9001",
            user_id="42",
        )
    )

    handled = await handle_memory_confirm_component(
        interaction,  # type: ignore[arg-type]
        on_borrar=lambda guild_id, user_id: ingress.handle_borrar_historial(
            guild_id=guild_id,
            user_id=user_id,
        ),
        on_perfil=lambda guild_id, user_id: ingress.handle_restablecer_perfil(
            guild_id=guild_id,
            user_id=user_id,
        ),
    )

    assert handled is True
    assert interaction.response.edited == [{"content": CANCELLED_REPLY, "view": None}]
    assert await admin.summary(user_id=USER, subject_id=SUBJECT) is not None


async def test_confirm_borrar_mutates_and_edits_success() -> None:
    admin = FakeStudentMemoryAdmin()
    admin.snapshots[(USER, SUBJECT)] = StmSnapshot(
        subject_id=SUBJECT,
        active_intent="limites",
        last_turn_at=datetime(2026, 7, 8, 12, 0, tzinfo=UTC),
        confidence=0.8,
        active_specialist=None,
    )
    ingress = make_slash_command_ingress(
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        memory_admin=admin,
    )
    interaction = _FakeInteraction(
        custom_id=encode_memory_confirm_custom_id(
            action=ACTION_BORRAR,
            step="confirm",
            guild_id="9001",
            user_id="42",
        )
    )

    handled = await handle_memory_confirm_component(
        interaction,  # type: ignore[arg-type]
        on_borrar=lambda guild_id, user_id: ingress.handle_borrar_historial(
            guild_id=guild_id,
            user_id=user_id,
        ),
        on_perfil=lambda guild_id, user_id: ingress.handle_restablecer_perfil(
            guild_id=guild_id,
            user_id=user_id,
        ),
    )

    assert handled is True
    assert interaction.response.deferred is True
    assert interaction._edited_original == [{"content": MEMORY_CLEARED_REPLY, "view": None}]
    assert await admin.summary(user_id=USER, subject_id=SUBJECT) is None


async def test_confirm_perfil_resets_preferences() -> None:
    follow_up = FakeFollowUpStore()
    await follow_up.set_follow_up(
        user_id=USER, subject_id=SUBJECT, enabled=True, dm_contactable=True
    )
    ingress = make_slash_command_ingress(
        subject_registry=InMemorySubjectRegistry(registrations={SUBJECT: _registration()}),
        follow_up_store=follow_up,
    )
    interaction = _FakeInteraction(
        custom_id=encode_memory_confirm_custom_id(
            action=ACTION_PERFIL,
            step="confirm",
            guild_id="9001",
            user_id="42",
        )
    )

    handled = await handle_memory_confirm_component(
        interaction,  # type: ignore[arg-type]
        on_borrar=lambda guild_id, user_id: ingress.handle_borrar_historial(
            guild_id=guild_id,
            user_id=user_id,
        ),
        on_perfil=lambda guild_id, user_id: ingress.handle_restablecer_perfil(
            guild_id=guild_id,
            user_id=user_id,
        ),
    )

    assert handled is True
    assert interaction._edited_original == [{"content": PROFILE_RESET_REPLY, "view": None}]
    preferences = await follow_up.get_preferences(user_id=USER, subject_id=SUBJECT)
    assert preferences.dm_contactable is False


async def test_other_user_cannot_confirm() -> None:
    interaction = _FakeInteraction(
        custom_id=encode_memory_confirm_custom_id(
            action=ACTION_BORRAR,
            step="confirm",
            guild_id="9001",
            user_id="42",
        ),
        user_id=99,
    )

    handled = await handle_memory_confirm_component(
        interaction,  # type: ignore[arg-type]
        on_borrar=lambda *_: _never(),
        on_perfil=lambda *_: _never(),
    )

    assert handled is True
    assert interaction.response.sent == [{"content": UNAUTHORIZED_REPLY, "ephemeral": True}]


async def _never() -> str:
    raise AssertionError("mutation must not run")
