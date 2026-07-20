"""Unit tests for the DM-only /cambiar-materia subject switch command gateway."""

from __future__ import annotations

from typing import cast

import discord
from discord import app_commands
from tests.fakes.crisis_escalation import FakeCrisisEscalation
from tests.fakes.dm_subject_binding import FakeDmSubjectBinding
from tests.fakes.dm_subject_candidate_resolver import FakeDmSubjectCandidateResolver
from tests.fakes.safety_classifier import FakeSafetyClassifier
from tests.fakes.slash_command_ingress import make_slash_command_ingress
from tests.fakes.subject_registry import make_subject_registration, make_subject_registry

from discord_bot.adapters.discord.bot_runner import StudentMentionDiscordClient
from discord_bot.adapters.discord.slash_command_ingress import SlashCommandIngress
from discord_bot.adapters.discord.subject_switch_command_gateway import (
    SUBJECT_SWITCH_NO_ELIGIBLE_REPLY,
    SUBJECT_SWITCH_REJECTED_REPLY,
    SubjectSwitchCommandGateway,
    filter_options_by_prefix,
)
from discord_bot.adapters.discord.teacher_command_gateway import TeacherCommandGateway
from discord_bot.domain.models import (
    GuildId,
    SubjectDisplayName,
    SubjectId,
    UserId,
)

STUDENT_A = UserId("student-a")
STUDENT_B = UserId("student-b")
ALGEBRA = SubjectId("algebra")
STRUCTURES = SubjectId("structures")


def _gateway(
    *,
    eligible: dict[UserId, tuple[SubjectId, ...]] | None = None,
    binding: FakeDmSubjectBinding | None = None,
) -> tuple[SubjectSwitchCommandGateway, FakeDmSubjectBinding]:
    registry = make_subject_registry(
        registrations={
            ALGEBRA: make_subject_registration(
                subject_id=ALGEBRA,
                guild_id=GuildId("guild-algebra"),
                display_name=SubjectDisplayName("Álgebra"),
            ),
            STRUCTURES: make_subject_registration(
                subject_id=STRUCTURES,
                guild_id=GuildId("guild-structures"),
                display_name=SubjectDisplayName("Estructuras de Datos"),
            ),
        }
    )
    binding = binding or FakeDmSubjectBinding()
    gateway = SubjectSwitchCommandGateway(
        subject_registry=registry,
        dm_candidate_resolver=FakeDmSubjectCandidateResolver(eligible),
        dm_binding=binding,
    )
    return gateway, binding


async def test_eligible_options_returns_id_and_display_name_sorted() -> None:
    gateway, _ = _gateway(
        eligible={STUDENT_A: (STRUCTURES, ALGEBRA)},
    )

    options = await gateway.eligible_options(str(STUDENT_A))

    assert options == (
        (ALGEBRA, SubjectDisplayName("Álgebra")),
        (STRUCTURES, SubjectDisplayName("Estructuras de Datos")),
    )


async def test_eligible_options_sorted_by_display_name_not_subject_id() -> None:
    # ids and visible names sort in opposite orders, and the accented 'Á' must
    # fold to 'a' rather than land past 'Z' as a naive code-point sort would.
    late_id_early_name = SubjectId("zzz-algebra")
    early_id_late_name = SubjectId("aaa-zoologia")
    registry = make_subject_registry(
        registrations={
            late_id_early_name: make_subject_registration(
                subject_id=late_id_early_name,
                guild_id=GuildId("guild-1"),
                display_name=SubjectDisplayName("Álgebra"),
            ),
            early_id_late_name: make_subject_registration(
                subject_id=early_id_late_name,
                guild_id=GuildId("guild-2"),
                display_name=SubjectDisplayName("Zoología"),
            ),
        }
    )
    gateway = SubjectSwitchCommandGateway(
        subject_registry=registry,
        dm_candidate_resolver=FakeDmSubjectCandidateResolver(
            {STUDENT_A: (early_id_late_name, late_id_early_name)}
        ),
        dm_binding=FakeDmSubjectBinding(),
    )

    options = await gateway.eligible_options(str(STUDENT_A))

    assert options == (
        (late_id_early_name, SubjectDisplayName("Álgebra")),
        (early_id_late_name, SubjectDisplayName("Zoología")),
    )


async def test_eligible_options_empty_when_no_candidates() -> None:
    gateway, _ = _gateway(eligible={})

    options = await gateway.eligible_options(str(STUDENT_A))

    assert options == ()


async def test_bind_valid_subject_writes_binding_and_confirms() -> None:
    gateway, binding = _gateway(eligible={STUDENT_A: (ALGEBRA,)})

    reply = await gateway.bind(user_id=str(STUDENT_A), subject_id=str(ALGEBRA))

    assert await binding.bound_subject(user_id=STUDENT_A) == ALGEBRA
    assert "Álgebra" in reply


async def test_bind_ineligible_subject_rejected_without_write() -> None:
    gateway, binding = _gateway(eligible={STUDENT_A: (ALGEBRA,)})

    reply = await gateway.bind(user_id=str(STUDENT_A), subject_id=str(STRUCTURES))

    assert reply == SUBJECT_SWITCH_REJECTED_REPLY
    assert await binding.bound_subject(user_id=STUDENT_A) is None


async def test_bind_unknown_subject_rejected_without_write() -> None:
    gateway, binding = _gateway(eligible={STUDENT_A: (ALGEBRA,)})

    reply = await gateway.bind(user_id=str(STUDENT_A), subject_id="unknown-subject")

    assert reply == SUBJECT_SWITCH_REJECTED_REPLY
    assert await binding.bound_subject(user_id=STUDENT_A) is None


async def test_bind_is_partitioned_per_user() -> None:
    shared_binding = FakeDmSubjectBinding()
    gateway, binding = _gateway(
        eligible={STUDENT_A: (ALGEBRA,), STUDENT_B: (STRUCTURES,)},
        binding=shared_binding,
    )

    await gateway.bind(user_id=str(STUDENT_A), subject_id=str(ALGEBRA))

    assert await binding.bound_subject(user_id=STUDENT_A) == ALGEBRA
    assert await binding.bound_subject(user_id=STUDENT_B) is None


def _ingress_for_subject_switch(
    gateway: SubjectSwitchCommandGateway,
) -> SlashCommandIngress:
    return make_slash_command_ingress(subject_switch_gateway=gateway)


def test_register_subject_switch_command_adds_dm_only_command() -> None:
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    gateway, _ = _gateway()
    ingress = _ingress_for_subject_switch(gateway)

    ingress.register_subject_switch_command(tree)

    names = {command.name for command in tree.get_commands()}
    assert names == {"cambiar-materia"}


def test_subject_switch_command_excluded_from_guild_copy() -> None:
    """The DM-only command must never leak into copy_global_to(guild).

    ADR-0005 requires registering it *after* the per-guild copy loop runs in
    setup_hook, since discord.py's copy_global_to has no exclusion mechanism.
    This test locks in that ordering contract.
    """
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    ingress = make_slash_command_ingress()
    ingress.register_feedback_commands(tree)
    guild = discord.Object(id=123)

    tree.copy_global_to(guild=guild)
    subject_switch_gateway, _ = _gateway()
    _ingress_for_subject_switch(subject_switch_gateway).register_subject_switch_command(tree)

    guild_names = {command.name for command in tree.get_commands(guild=guild)}
    global_names = {command.name for command in tree.get_commands()}
    assert "cambiar-materia" not in guild_names
    assert "cambiar-materia" in global_names


class _FakeResponse:
    async def defer(self, *, ephemeral: bool = False) -> None:
        del ephemeral


class _FakeFollowup:
    def __init__(self) -> None:
        self.sent: list[tuple[str, object | None]] = []

    async def send(
        self, content: str, *, view: object | None = None, ephemeral: bool = False
    ) -> None:
        del ephemeral
        self.sent.append((content, view))


class _FakeUser:
    def __init__(self, user_id: str) -> None:
        self.id = user_id


class _FakeInteraction:
    def __init__(self, user_id: str) -> None:
        self.user = _FakeUser(user_id)
        self.response = _FakeResponse()
        self.followup = _FakeFollowup()


def _registered_command(gateway: SubjectSwitchCommandGateway) -> app_commands.Command:
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    _ingress_for_subject_switch(gateway).register_subject_switch_command(tree)
    (command,) = tree.get_commands()
    assert isinstance(command, app_commands.Command)
    return command


def test_filter_options_by_prefix_is_case_and_accent_insensitive() -> None:
    options = (
        (ALGEBRA, SubjectDisplayName("Álgebra")),
        (STRUCTURES, SubjectDisplayName("Estructuras de Datos")),
    )

    assert filter_options_by_prefix(options, prefix="al") == (options[0],)
    assert filter_options_by_prefix(options, prefix="ÁL") == (options[0],)
    assert filter_options_by_prefix(options, prefix="estruc") == (options[1],)


def test_filter_options_by_prefix_empty_prefix_returns_first_page() -> None:
    options = tuple(
        (SubjectId(f"subject-{index:02d}"), SubjectDisplayName(f"Materia {index:02d}"))
        for index in range(30)
    )

    filtered = filter_options_by_prefix(options, prefix="")

    assert len(filtered) == 25
    assert filtered[0][0] == SubjectId("subject-00")
    assert filtered[-1][0] == SubjectId("subject-24")


def test_filter_options_by_prefix_reaches_subjects_beyond_first_25() -> None:
    options = tuple(
        (SubjectId(f"subject-{index:02d}"), SubjectDisplayName(f"Materia {index:02d}"))
        for index in range(30)
    )

    filtered = filter_options_by_prefix(options, prefix="Materia 2")

    assert (SubjectId("subject-29"), SubjectDisplayName("Materia 29")) in filtered
    assert all(str(display).startswith("Materia 2") for _, display in filtered)


async def test_autocomplete_returns_choices_with_display_name_and_subject_id() -> None:
    gateway, _ = _gateway(eligible={STUDENT_A: (STRUCTURES, ALGEBRA)})
    command = _registered_command(gateway)
    autocomplete = command._params["materia"].autocomplete
    assert autocomplete is not None
    interaction = _FakeInteraction(str(STUDENT_A))

    choices = await autocomplete(interaction, "ál")  # type: ignore[arg-type]

    assert choices == [app_commands.Choice(name="Álgebra", value=str(ALGEBRA))]


async def test_command_binds_selected_subject_and_acks_without_view() -> None:
    gateway, binding = _gateway(eligible={STUDENT_A: (ALGEBRA,)})
    command = _registered_command(gateway)
    interaction = _FakeInteraction(str(STUDENT_A))

    await command.callback(interaction, str(ALGEBRA))  # type: ignore[arg-type]

    content, view = interaction.followup.sent[-1]
    assert "Álgebra" in content
    assert view is None
    assert await binding.bound_subject(user_id=STUDENT_A) == ALGEBRA


async def test_command_rejects_free_text_that_is_not_an_eligible_subject_id() -> None:
    gateway, binding = _gateway(eligible={STUDENT_A: (ALGEBRA,)})
    command = _registered_command(gateway)
    interaction = _FakeInteraction(str(STUDENT_A))

    await command.callback(interaction, "Álgebra")  # type: ignore[arg-type]

    content, view = interaction.followup.sent[-1]
    assert content == SUBJECT_SWITCH_REJECTED_REPLY
    assert view is None
    assert await binding.bound_subject(user_id=STUDENT_A) is None


async def test_command_replies_without_view_when_no_eligible_subjects() -> None:
    gateway, _ = _gateway(eligible={})
    command = _registered_command(gateway)
    interaction = _FakeInteraction(str(STUDENT_A))

    await command.callback(interaction, str(ALGEBRA))  # type: ignore[arg-type]

    content, view = interaction.followup.sent[-1]
    assert content == SUBJECT_SWITCH_NO_ELIGIBLE_REPLY
    assert view is None


async def test_setup_hook_global_sync_publishes_only_the_dm_only_command() -> None:
    """The global sync must carry ONLY the DM-only command.

    Guild-only commands are registered globally so copy_global_to can replicate
    them per guild; setup_hook must clear them from the global scope before the
    global sync, or every guild-only command leaks into all guilds and DMs
    (ADR-0005). The narrower ordering test above cannot catch that leak because
    it never exercises setup_hook's clear + global-sync step.
    """
    subject_switch_gateway, _ = _gateway()
    ingress = make_slash_command_ingress(
        teacher_gateway=cast(TeacherCommandGateway, object()),
        subject_switch_gateway=subject_switch_gateway,
    )

    async def _guild_ids() -> tuple[str, ...]:
        return ("123",)

    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=ingress,
        slash_guild_ids_provider=_guild_ids,
    )

    synced: list[tuple[discord.abc.Snowflake | None, set[str]]] = []

    async def _record_sync(*, guild: discord.abc.Snowflake | None = None) -> list[object]:
        synced.append((guild, {command.name for command in client.tree.get_commands(guild=guild)}))
        return []

    client.tree.sync = _record_sync  # type: ignore[method-assign,assignment]

    await client.setup_hook()

    global_scopes = [names for guild, names in synced if guild is None]
    guild_scopes = [names for guild, names in synced if guild is not None]
    assert global_scopes == [{"cambiar-materia"}]
    assert any("actualizar-catedra" in names for names in guild_scopes)
    assert all("cambiar-materia" not in names for names in guild_scopes)


async def test_setup_hook_syncs_guilds_when_only_feedback_command_registered() -> None:
    """Feedback/follow-up gateways must also trigger the per-guild sync.

    Neither is teacher/memory, so if their branches don't set registered=True the
    guild loop is skipped and the command is never published to any guild.
    """

    ingress = make_slash_command_ingress(
        subject_registry=make_subject_registry(
            registrations={
                ALGEBRA: make_subject_registration(subject_id=ALGEBRA, guild_id=GuildId("guild-1")),
            }
        ),
        safety_classifier=FakeSafetyClassifier(),
        crisis_escalation=FakeCrisisEscalation(),
        feedback_intake=_NullFeedbackIntake(),
    )

    async def _guild_ids() -> tuple[str, ...]:
        return ("123",)

    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=ingress,
        slash_guild_ids_provider=_guild_ids,
    )

    synced_guilds: list[discord.abc.Snowflake | None] = []

    async def _record_sync(*, guild: discord.abc.Snowflake | None = None) -> list[object]:
        synced_guilds.append(guild)
        return []

    client.tree.sync = _record_sync  # type: ignore[method-assign,assignment]

    await client.setup_hook()

    assert any(guild is not None for guild in synced_guilds)


class _NullFeedbackIntake:
    async def handle(self, *, subject_id: SubjectId, message: str) -> None:
        del subject_id, message
        raise AssertionError("not exercised in this test")
