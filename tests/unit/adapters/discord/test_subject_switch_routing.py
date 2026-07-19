"""Subject-switch binding → SubjectRouter precedence and memory partition."""

from __future__ import annotations

from langgraph.store.memory import InMemoryStore
from tests.fakes.discord_membership import FakeDiscordMembershipReader
from tests.fakes.dm_subject_candidate_resolver import FakeDmSubjectCandidateResolver
from tests.fakes.subject_registry import make_subject_registration, make_subject_registry

from discord_bot.adapters.discord.subject_switch_command_gateway import (
    SUBJECT_SWITCH_REJECTED_REPLY,
    SubjectSwitchCommandGateway,
)
from discord_bot.domain.models import (
    GuildId,
    SubjectDisplayName,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.subject_router import SubjectRouterRequest
from discord_bot.domain.subject import Resolved
from discord_bot.graph.memory.dm_binding import StoreDmSubjectBinding
from discord_bot.infrastructure.dm_subject_candidate_resolver import (
    RegistryBackedDmSubjectCandidateResolver,
)
from discord_bot.infrastructure.in_memory_subject_router import InMemorySubjectRouter

USER = UserId("student-1")
GUILD_ALGEBRA = GuildId("guild-algebra")
ALGEBRA = SubjectId("algebra")
STRUCTURES = SubjectId("structures")


def _registry():
    return make_subject_registry(
        registrations={
            ALGEBRA: make_subject_registration(
                subject_id=ALGEBRA,
                guild_id=GUILD_ALGEBRA,
                display_name=SubjectDisplayName("Álgebra"),
            ),
            STRUCTURES: make_subject_registration(
                subject_id=STRUCTURES,
                guild_id=GuildId("guild-structures"),
                display_name=SubjectDisplayName("Estructuras"),
            ),
        }
    )


def _router(registry, *, user_candidates: dict[UserId, list[SubjectId]]):
    membership = FakeDiscordMembershipReader()
    for user_id, candidates in user_candidates.items():
        for subject_id in candidates:
            registration = registry.registrations[subject_id]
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


async def test_bind_then_next_dm_resolves_via_subject_router() -> None:
    store = InMemoryStore()
    binding = StoreDmSubjectBinding(store=store)
    registry = _registry()
    gateway = SubjectSwitchCommandGateway(
        subject_registry=registry,
        dm_candidate_resolver=FakeDmSubjectCandidateResolver({USER: (ALGEBRA, STRUCTURES)}),
        dm_binding=binding,
    )
    router = _router(registry, user_candidates={USER: [ALGEBRA, STRUCTURES]})

    reply = await gateway.bind(user_id=str(USER), subject_id=str(STRUCTURES))
    bound = await binding.bound_subject(user_id=USER)
    result = await router.resolve(
        SubjectRouterRequest(user_id=USER, bound_subject_id=bound),
    )

    assert "Estructuras" in reply
    assert bound == STRUCTURES
    assert result == Resolved(subject_id=STRUCTURES)
    assert await store.asearch(("ltm",)) == []
    assert await store.asearch(("session",)) == []


async def test_guild_routing_ignores_subject_switch_binding() -> None:
    store = InMemoryStore()
    binding = StoreDmSubjectBinding(store=store)
    registry = _registry()
    gateway = SubjectSwitchCommandGateway(
        subject_registry=registry,
        dm_candidate_resolver=FakeDmSubjectCandidateResolver({USER: (ALGEBRA, STRUCTURES)}),
        dm_binding=binding,
    )
    router = _router(
        registry,
        user_candidates={USER: [ALGEBRA, STRUCTURES]},
    )
    await gateway.bind(user_id=str(USER), subject_id=str(STRUCTURES))
    bound = await binding.bound_subject(user_id=USER)

    result = await router.resolve(
        SubjectRouterRequest(
            user_id=USER,
            guild_id=GUILD_ALGEBRA,
            bound_subject_id=bound,
        ),
    )

    assert result == Resolved(subject_id=ALGEBRA)


async def test_rejected_bind_writes_neither_binding_nor_ltm() -> None:
    store = InMemoryStore()
    binding = StoreDmSubjectBinding(store=store)
    registry = _registry()
    gateway = SubjectSwitchCommandGateway(
        subject_registry=registry,
        dm_candidate_resolver=FakeDmSubjectCandidateResolver({USER: (ALGEBRA,)}),
        dm_binding=binding,
    )

    reply = await gateway.bind(user_id=str(USER), subject_id=str(STRUCTURES))

    assert reply == SUBJECT_SWITCH_REJECTED_REPLY
    assert await binding.bound_subject(user_id=USER) is None
    assert await store.asearch(("ltm",)) == []
    assert await store.asearch(("dm_binding",)) == []
