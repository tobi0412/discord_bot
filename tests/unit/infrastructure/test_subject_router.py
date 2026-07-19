"""Behavior tests for SubjectRouter resolution rules."""

from __future__ import annotations

from discord_bot.domain.models import (
    GuildId,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.subject_router import SubjectRouterRequest
from discord_bot.domain.subject import (
    NeedsDisambiguation,
    Resolved,
    UnknownGuild,
)
from discord_bot.infrastructure.dm_subject_candidate_resolver import (
    RegistryBackedDmSubjectCandidateResolver,
)
from discord_bot.infrastructure.in_memory_subject_router import InMemorySubjectRouter
from tests.fakes.discord_membership import FakeDiscordMembershipReader
from tests.fakes.subject_registry import make_subject_registration, make_subject_registry

USER = UserId("student-1")
GUILD_ALGEBRA = GuildId("guild-algebra")
SUBJECT_ALGEBRA = SubjectId("algebra")
SUBJECT_STRUCTURES = SubjectId("structures")
SUBJECT_PHYSICS = SubjectId("physics")


def _router(
    *,
    guild_to_subject: dict[GuildId, SubjectId] | None = None,
    user_candidates: dict[UserId, list[SubjectId]] | None = None,
) -> InMemorySubjectRouter:
    guild_to_subject = guild_to_subject or {}
    subject_to_guild = {subject_id: guild_id for guild_id, subject_id in guild_to_subject.items()}
    for candidates in (user_candidates or {}).values():
        for subject_id in candidates:
            subject_to_guild.setdefault(subject_id, GuildId(f"guild-{subject_id}"))

    registrations = {
        subject_id: make_subject_registration(subject_id=subject_id, guild_id=guild_id)
        for subject_id, guild_id in subject_to_guild.items()
    }
    registry = make_subject_registry(registrations=registrations)
    membership = FakeDiscordMembershipReader()
    for user_id, candidates in (user_candidates or {}).items():
        for subject_id in candidates:
            registration = registrations[subject_id]
            membership.grant_role(
                user_id=user_id,
                guild_id=registration.guild_id,
                role_id=registration.student_role_id,
            )

    return InMemorySubjectRouter(
        registry,
        RegistryBackedDmSubjectCandidateResolver(
            subject_registry=registry,
            membership_reader=membership,
        ),
    )


async def test_in_guild_known_guild_resolves_subject() -> None:
    router = _router(guild_to_subject={GUILD_ALGEBRA: SUBJECT_ALGEBRA})

    result = await router.resolve(
        SubjectRouterRequest(user_id=USER, guild_id=GUILD_ALGEBRA),
    )

    assert result == Resolved(subject_id=SUBJECT_ALGEBRA)


async def test_in_guild_unknown_guild_returns_unknown_guild() -> None:
    router = _router()

    result = await router.resolve(
        SubjectRouterRequest(user_id=USER, guild_id=GuildId("missing-guild")),
    )

    assert result == UnknownGuild()


async def test_in_guild_ignores_dm_binding_and_explicit_switch() -> None:
    router = _router(
        guild_to_subject={GUILD_ALGEBRA: SUBJECT_ALGEBRA},
        user_candidates={USER: [SUBJECT_STRUCTURES]},
    )

    result = await router.resolve(
        SubjectRouterRequest(
            user_id=USER,
            guild_id=GUILD_ALGEBRA,
            bound_subject_id=SUBJECT_STRUCTURES,
            switched_subject_id=SUBJECT_STRUCTURES,
        ),
    )

    assert result == Resolved(subject_id=SUBJECT_ALGEBRA)


async def test_dm_valid_session_binding_resolves() -> None:
    router = _router(user_candidates={USER: [SUBJECT_ALGEBRA, SUBJECT_STRUCTURES]})

    result = await router.resolve(
        SubjectRouterRequest(user_id=USER, bound_subject_id=SUBJECT_STRUCTURES),
    )

    assert result == Resolved(subject_id=SUBJECT_STRUCTURES)


async def test_dm_explicit_switch_beats_session_binding_on_same_turn() -> None:
    router = _router(user_candidates={USER: [SUBJECT_ALGEBRA, SUBJECT_STRUCTURES]})

    result = await router.resolve(
        SubjectRouterRequest(
            user_id=USER,
            bound_subject_id=SUBJECT_ALGEBRA,
            switched_subject_id=SUBJECT_STRUCTURES,
        ),
    )

    assert result == Resolved(subject_id=SUBJECT_STRUCTURES)


async def test_dm_invalid_session_binding_falls_through_to_single_candidate_resolve() -> None:
    router = _router(user_candidates={USER: [SUBJECT_ALGEBRA]})

    result = await router.resolve(
        SubjectRouterRequest(user_id=USER, bound_subject_id=SUBJECT_PHYSICS),
    )

    assert result == Resolved(subject_id=SUBJECT_ALGEBRA)


async def test_dm_invalid_session_binding_falls_through_to_disambiguation() -> None:
    router = _router(user_candidates={USER: [SUBJECT_STRUCTURES, SUBJECT_ALGEBRA]})

    result = await router.resolve(
        SubjectRouterRequest(user_id=USER, bound_subject_id=SUBJECT_PHYSICS),
    )

    assert result == NeedsDisambiguation(
        eligible_subjects=(SUBJECT_ALGEBRA, SUBJECT_STRUCTURES),
    )


async def test_dm_invalid_explicit_switch_falls_through_to_valid_binding() -> None:
    router = _router(user_candidates={USER: [SUBJECT_ALGEBRA]})

    result = await router.resolve(
        SubjectRouterRequest(
            user_id=USER,
            bound_subject_id=SUBJECT_ALGEBRA,
            switched_subject_id=SUBJECT_PHYSICS,
        ),
    )

    assert result == Resolved(subject_id=SUBJECT_ALGEBRA)


async def test_dm_no_binding_or_switch_with_zero_candidates_needs_disambiguation() -> None:
    router = _router(user_candidates={USER: []})

    result = await router.resolve(SubjectRouterRequest(user_id=USER))

    assert result == NeedsDisambiguation(eligible_subjects=())


async def test_dm_no_binding_or_switch_with_one_candidate_resolves_silently() -> None:
    router = _router(user_candidates={USER: [SUBJECT_ALGEBRA]})

    result = await router.resolve(SubjectRouterRequest(user_id=USER))

    assert result == Resolved(subject_id=SUBJECT_ALGEBRA)


async def test_dm_no_binding_or_switch_with_multiple_candidates_needs_disambiguation() -> None:
    router = _router(
        user_candidates={USER: [SUBJECT_STRUCTURES, SUBJECT_ALGEBRA, SUBJECT_PHYSICS]},
    )

    result = await router.resolve(SubjectRouterRequest(user_id=USER))

    assert result == NeedsDisambiguation(
        eligible_subjects=(SUBJECT_ALGEBRA, SUBJECT_PHYSICS, SUBJECT_STRUCTURES),
    )
