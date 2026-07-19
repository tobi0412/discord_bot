"""Behavior tests for DM subject candidate resolution."""

from __future__ import annotations

from discord_bot.domain.models import (
    GuildId,
    SubjectId,
    UserId,
)
from discord_bot.infrastructure.dm_subject_candidate_resolver import (
    RegistryBackedDmSubjectCandidateResolver,
)
from tests.fakes.discord_membership import FakeDiscordMembershipReader
from tests.fakes.subject_registry import make_subject_registration, make_subject_registry

USER = UserId("student-1")
SUBJECT_ALGEBRA = SubjectId("algebra")
SUBJECT_STRUCTURES = SubjectId("structures")
SUBJECT_PHYSICS = SubjectId("physics")


async def test_candidates_are_filtered_by_current_student_role_and_sorted() -> None:
    algebra = make_subject_registration(
        subject_id=SUBJECT_ALGEBRA,
        guild_id=GuildId("guild-algebra"),
    )
    structures = make_subject_registration(
        subject_id=SUBJECT_STRUCTURES,
        guild_id=GuildId("guild-structures"),
    )
    physics = make_subject_registration(
        subject_id=SUBJECT_PHYSICS,
        guild_id=GuildId("guild-physics"),
    )
    registry = make_subject_registry(
        registrations={
            SUBJECT_STRUCTURES: structures,
            SUBJECT_ALGEBRA: algebra,
            SUBJECT_PHYSICS: physics,
        }
    )
    membership = FakeDiscordMembershipReader()
    membership.grant_role(
        user_id=USER,
        guild_id=structures.guild_id,
        role_id=structures.student_role_id,
    )
    membership.grant_role(
        user_id=USER,
        guild_id=algebra.guild_id,
        role_id=algebra.student_role_id,
    )

    resolver = RegistryBackedDmSubjectCandidateResolver(
        subject_registry=registry,
        membership_reader=membership,
    )

    assert await resolver.eligible_subjects(USER) == (
        SUBJECT_ALGEBRA,
        SUBJECT_STRUCTURES,
    )
