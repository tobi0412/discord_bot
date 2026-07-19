"""Tests for shared domain models."""

from __future__ import annotations

from datetime import UTC, datetime

from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    DiscordChannelId,
    DiscordSurface,
    GuildId,
    OriginVisibility,
    ParticipantRole,
    SubjectId,
    UserId,
)
from discord_bot.domain.turn import (
    AgentResult,
    ChannelMetadata,
    SpecialistReply,
    StmSnapshot,
    TurnContext,
    ValidatedCode,
)


def test_identifier_newtypes_are_distinct_strings() -> None:
    subject_id = SubjectId("sub-1")
    user_id = UserId("user-1")
    guild_id = GuildId("guild-1")

    assert subject_id == "sub-1"
    assert user_id == "user-1"
    assert guild_id == "guild-1"


def test_enum_value_sets_match_context() -> None:
    assert set(OriginVisibility) == {OriginVisibility.PUBLIC, OriginVisibility.DM}
    assert set(AssistanceMode) == {
        AssistanceMode.NORMAL,
        AssistanceMode.GUIDED_ONLY,
        AssistanceMode.REFUSE_SOLUTION,
    }
    assert set(CrisisLevel) == {
        CrisisLevel.NONE,
        CrisisLevel.DISTRESS,
        CrisisLevel.SELF_HARM_AMBIGUOUS,
        CrisisLevel.SELF_HARM_EXPLICIT,
        CrisisLevel.IMMINENT_RISK,
    }
    assert set(DiscordSurface) == {
        DiscordSurface.STUDENT_PUBLIC,
        DiscordSurface.TEACHER_MATERIAL,
        DiscordSurface.TEACHER_DIGEST,
        DiscordSurface.TEACHER_CRISIS,
    }
    assert set(ParticipantRole) == {
        ParticipantRole.STUDENT,
        ParticipantRole.TEACHER,
        ParticipantRole.ASSISTANT,
        ParticipantRole.UNKNOWN,
    }


def test_turn_context_allows_unresolved_subject_in_dm() -> None:
    context = TurnContext(
        subject_id=None,
        user_id=UserId("student-42"),
        message="Which subject is this for?",
        origin_visibility=OriginVisibility.DM,
        role=ParticipantRole.STUDENT,
        channel=ChannelMetadata(
            discord_surface=None,
            channel_id=None,
            guild_id=None,
        ),
        validated_code=None,
        stm=None,
    )

    assert context.subject_id is None


def test_turn_context_is_constructable_with_optional_fields() -> None:
    now = datetime(2026, 6, 30, 12, 0, tzinfo=UTC)
    context = TurnContext(
        subject_id=SubjectId("algebra"),
        user_id=UserId("student-42"),
        message="How do I solve this recurrence?",
        origin_visibility=OriginVisibility.PUBLIC,
        role=ParticipantRole.STUDENT,
        channel=ChannelMetadata(
            discord_surface=DiscordSurface.STUDENT_PUBLIC,
            channel_id=DiscordChannelId("chan-1"),
            guild_id=GuildId("guild-1"),
        ),
        validated_code=ValidatedCode(text="print('hi')"),
        stm=StmSnapshot(
            subject_id=SubjectId("algebra"),
            active_intent="practice",
            last_turn_at=now,
            confidence=0.9,
        ),
    )

    assert context.subject_id == "algebra"
    assert context.validated_code is not None
    assert context.validated_code.text == "print('hi')"
    assert context.stm is not None
    assert context.stm.subject_id == "algebra"
    assert context.stm.last_turn_at == now


def test_stm_may_hold_dm_binding_while_turn_subject_unresolved() -> None:
    binding = SubjectId("physics")
    stm = StmSnapshot(
        subject_id=binding,
        active_intent=None,
        last_turn_at=None,
        confidence=None,
    )
    context = TurnContext(
        subject_id=None,
        user_id=UserId("student-1"),
        message="follow-up question",
        origin_visibility=OriginVisibility.DM,
        role=ParticipantRole.STUDENT,
        channel=ChannelMetadata(
            discord_surface=None,
            channel_id=None,
            guild_id=None,
        ),
        validated_code=None,
        stm=stm,
    )

    assert context.subject_id is None
    assert context.stm is not None
    assert context.stm.subject_id == binding


def test_specialist_reply_and_agent_result_alias() -> None:
    reply = SpecialistReply(
        body="Try breaking the problem into smaller steps.",
        handoff_required=False,
        requested_assistance_mode=AssistanceMode.GUIDED_ONLY,
    )
    result: AgentResult = reply

    assert result.body == "Try breaking the problem into smaller steps."
    assert result.handoff_required is False
    assert result.requested_assistance_mode == AssistanceMode.GUIDED_ONLY


def test_specialist_reply_allows_empty_body_on_handoff() -> None:
    reply = SpecialistReply(body="", handoff_required=True)

    assert reply.body == ""
    assert reply.handoff_required is True
