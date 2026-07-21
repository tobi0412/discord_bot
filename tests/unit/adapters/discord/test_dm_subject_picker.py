"""Unit tests for DM subject-picker select custom_ids and handlers."""

from __future__ import annotations

from datetime import time
from typing import Any

from discord_bot.adapters.discord.dm_subject_picker import (
    DM_SUBJECT_SELECT_CUSTOM_ID,
    SubjectPickClaim,
    build_dm_subject_select_menu,
    handle_dm_subject_component,
    parse_dm_subject_select,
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


def _registration(subject_id: str, display_name: str) -> SubjectRegistration:
    return SubjectRegistration(
        subject_id=SubjectId(subject_id),
        display_name=SubjectDisplayName(display_name),
        guild_id=GuildId(f"guild-{subject_id}"),
        student_public_channel_id=DiscordChannelId("100"),
        teacher_material_channel_id=DiscordChannelId("101"),
        teacher_digest_channel_id=DiscordChannelId("102"),
        teacher_crisis_channel_id=DiscordChannelId("103"),
        student_role_id=DiscordRoleId("student"),
        teacher_role_id=DiscordRoleId("teacher"),
        assistant_role_id=DiscordRoleId("assistant"),
        course_timezone="America/Argentina/Buenos_Aires",
        quiet_hours_start=time(2, 0),
        quiet_hours_end=time(10, 0),
        digest_day=0,
        digest_hour=14,
    )


class _FakeResponse:
    def __init__(self) -> None:
        self.done = False
        self.edit_calls: list[dict[str, Any]] = []
        self.send_calls: list[dict[str, Any]] = []

    def is_done(self) -> bool:
        return self.done

    async def edit_message(self, **kwargs: Any) -> None:
        self.done = True
        self.edit_calls.append(kwargs)

    async def send_message(self, content: str = "", **kwargs: Any) -> None:
        self.done = True
        self.send_calls.append({"content": content, **kwargs})


class _FakeUser:
    def __init__(self, user_id: int) -> None:
        self.id = user_id


class _FakeInteraction:
    def __init__(
        self,
        *,
        custom_id: str,
        values: list[str] | None = None,
        user_id: int = 42,
        channel_id: int = 99,
    ) -> None:
        self.data: dict[str, Any] = {"custom_id": custom_id}
        if values is not None:
            self.data["values"] = values
        self.user = _FakeUser(user_id)
        self.channel_id = channel_id
        self.response = _FakeResponse()


class _RecordingCompleter:
    def __init__(self, claim: SubjectPickClaim | None) -> None:
        self.claim = claim
        self.claim_calls: list[dict[str, str]] = []
        self.replay_calls: list[tuple[SubjectPickClaim, str]] = []

    async def claim_subject_pick(
        self,
        *,
        user_id: str,
        subject_id: str,
    ) -> SubjectPickClaim | None:
        self.claim_calls.append({"user_id": user_id, "subject_id": subject_id})
        return self.claim

    async def replay_subject_pick(
        self,
        claim: SubjectPickClaim,
        *,
        channel_id: str,
    ) -> None:
        self.replay_calls.append((claim, channel_id))


def test_build_select_menu_uses_display_names_and_subject_ids() -> None:
    menu = build_dm_subject_select_menu(
        (
            _registration("algebra", "Algebra"),
            _registration("structures", "Estructuras de Datos"),
        )
    )
    assert menu.custom_id == DM_SUBJECT_SELECT_CUSTOM_ID
    assert [option.value for option in menu.options] == ["algebra", "structures"]
    assert [option.label for option in menu.options] == [
        "Algebra",
        "Estructuras de Datos",
    ]


def test_parse_dm_subject_select_reads_value() -> None:
    interaction = _FakeInteraction(
        custom_id=DM_SUBJECT_SELECT_CUSTOM_ID,
        values=["structures"],
    )
    parsed = parse_dm_subject_select(interaction)  # type: ignore[arg-type]
    assert parsed is not None
    assert parsed.subject_id == "structures"


def test_parse_dm_subject_select_rejects_other_custom_ids() -> None:
    interaction = _FakeInteraction(custom_id="a6cfg:v1:x:y:dates", values=["structures"])
    assert parse_dm_subject_select(interaction) is None  # type: ignore[arg-type]


async def test_handle_select_edits_ack_then_replays() -> None:
    claim = SubjectPickClaim(
        user_id=UserId("42"),
        subject_id=SubjectId("structures"),
        original_message="¿Me ayudás?",
        display_name="Estructuras de Datos",
    )
    completer = _RecordingCompleter(claim)
    interaction = _FakeInteraction(
        custom_id=DM_SUBJECT_SELECT_CUSTOM_ID,
        values=["structures"],
    )

    handled = await handle_dm_subject_component(
        interaction,  # type: ignore[arg-type]
        completer=completer,
    )

    assert handled is True
    assert completer.claim_calls == [{"user_id": "42", "subject_id": "structures"}]
    assert interaction.response.edit_calls == [{"content": claim.ack, "view": None}]
    assert completer.replay_calls == [(claim, "99")]


async def test_handle_select_without_pending_sends_ephemeral() -> None:
    completer = _RecordingCompleter(None)
    interaction = _FakeInteraction(
        custom_id=DM_SUBJECT_SELECT_CUSTOM_ID,
        values=["structures"],
    )

    handled = await handle_dm_subject_component(
        interaction,  # type: ignore[arg-type]
        completer=completer,
    )

    assert handled is True
    assert interaction.response.edit_calls == []
    assert len(interaction.response.send_calls) == 1
    assert "pendiente" in interaction.response.send_calls[0]["content"]
    assert completer.replay_calls == []
