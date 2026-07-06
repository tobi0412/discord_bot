"""Behavior tests for A1Coordinator."""

from __future__ import annotations

from discord_bot.application.agents.a1_coordinator import A1Coordinator
from discord_bot.domain.models import GuildId, SubjectDisplayName, SubjectId
from tests.fakes.llm_client import FakeLLMClient
from tests.fakes.subject_registry import make_subject_registration


async def test_a1_interprets_subject_choice_from_display_name_text() -> None:
    algebra = make_subject_registration(
        subject_id=SubjectId("algebra"),
        guild_id=GuildId("guild-algebra"),
        display_name=SubjectDisplayName("Algebra"),
    )
    structures = make_subject_registration(
        subject_id=SubjectId("structures"),
        guild_id=GuildId("guild-structures"),
        display_name=SubjectDisplayName("Estructuras de Datos"),
    )
    a1 = A1Coordinator(FakeLLMClient())

    choice = await a1.interpret_subject_choice(
        message="la de estructuras",
        candidates=(algebra, structures),
    )

    assert choice == structures.subject_id


async def test_a1_interprets_subject_choice_from_number() -> None:
    algebra = make_subject_registration(
        subject_id=SubjectId("algebra"),
        guild_id=GuildId("guild-algebra"),
        display_name=SubjectDisplayName("Algebra"),
    )
    structures = make_subject_registration(
        subject_id=SubjectId("structures"),
        guild_id=GuildId("guild-structures"),
        display_name=SubjectDisplayName("Estructuras de Datos"),
    )
    a1 = A1Coordinator(FakeLLMClient())

    choice = await a1.interpret_subject_choice(message="2", candidates=(algebra, structures))

    assert choice == structures.subject_id


async def test_a1_interprets_subject_choice_from_ordinal_phrase() -> None:
    algebra = make_subject_registration(
        subject_id=SubjectId("algebra"),
        guild_id=GuildId("guild-algebra"),
        display_name=SubjectDisplayName("Algebra"),
    )
    structures = make_subject_registration(
        subject_id=SubjectId("structures"),
        guild_id=GuildId("guild-structures"),
        display_name=SubjectDisplayName("Estructuras de Datos"),
    )
    a1 = A1Coordinator(FakeLLMClient())

    choice = await a1.interpret_subject_choice(
        message="la primera",
        candidates=(algebra, structures),
    )

    assert choice == algebra.subject_id


async def test_a1_rejects_llm_choice_outside_candidate_list() -> None:
    algebra = make_subject_registration(
        subject_id=SubjectId("algebra"),
        guild_id=GuildId("guild-algebra"),
        display_name=SubjectDisplayName("Algebra"),
    )
    a1 = A1Coordinator(FakeLLMClient(default_response='{"subject_id": "physics"}'))

    choice = await a1.interpret_subject_choice(
        message="la de física",
        candidates=(algebra,),
    )

    assert choice is None
