"""Behavior tests for A1Coordinator."""

from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver

from discord_bot.domain.models import (
    GuildId,
    SubjectDisplayName,
    SubjectId,
)
from discord_bot.domain.turn import ActiveSpecialist
from discord_bot.graph.agents.a1_coordinator import (
    A1BoundaryReply,
    A1Coordinator,
    A1Decomposition,
    build_a1_graph,
)
from tests.fakes.chat_model import FakeToolCallingChatModel, tool_call, tool_calls
from tests.fakes.subject_registry import make_subject_registration


def test_a1_graph_has_visible_linear_routing_nodes() -> None:
    graph = build_a1_graph(InMemorySaver()).get_graph()

    assert set(graph.nodes) == {
        "__start__",
        "a1_heuristic_hints",
        "a1_classify_or_decompose",
        "a1_boundary_or_route",
        "__end__",
    }
    assert {(edge.source, edge.target) for edge in graph.edges} == {
        ("__start__", "a1_heuristic_hints"),
        ("a1_heuristic_hints", "a1_classify_or_decompose"),
        ("a1_classify_or_decompose", "a1_boundary_or_route"),
        ("a1_boundary_or_route", "__end__"),
    }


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
    a1 = A1Coordinator(FakeToolCallingChatModel([]))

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
    a1 = A1Coordinator(FakeToolCallingChatModel([]))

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
    a1 = A1Coordinator(FakeToolCallingChatModel([]))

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
    a1 = A1Coordinator(
        FakeToolCallingChatModel([tool_call("ChooseSubject", {"subject_id": "physics"})])
    )

    choice = await a1.interpret_subject_choice(
        message="la de física",
        candidates=(algebra,),
    )

    assert choice is None


async def test_a1_routes_with_forced_specialist_tool_without_rewriting_message() -> None:
    message = "Necesito orientación con algo de la materia"
    chat_model = FakeToolCallingChatModel(
        [
            tool_call(
                "RouteToSpecialists",
                {"targets": ["a3", "a2"]},
            )
        ]
    )
    a1 = A1Coordinator(chat_model)

    result = await a1.route(message=message)

    assert isinstance(result, A1Decomposition)
    assert chat_model.bindings[0][1] == "any"
    assert result.proposed_active_specialist is ActiveSpecialist.TUTOR
    assert [(task.target, task.message) for task in result.sub_tasks] == [
        (ActiveSpecialist.TUTOR, message),
        (ActiveSpecialist.ADMIN, message),
    ]


async def test_a1_keeps_heuristics_without_llm_when_message_is_fully_covered() -> None:
    """Pure admin phrasing must not pay for a RouteToSpecialists call."""
    chat_model = FakeToolCallingChatModel([])
    a1 = A1Coordinator(chat_model)

    result = await a1.route(message="¿Cuál es la fecha del primer parcial?")

    assert isinstance(result, A1Decomposition)
    assert [task.target for task in result.sub_tasks] == [ActiveSpecialist.ADMIN]
    assert chat_model.invocations == []


async def test_a1_forces_llm_when_heuristics_leave_uncovered_residue() -> None:
    """Admin heuristics must not hide a pedagogical clause that they do not cover."""
    message = "cual es la fecha del primer parcial?\n\nque es la economia? dame una clase"
    chat_model = FakeToolCallingChatModel(
        [tool_call("RouteToSpecialists", {"targets": ["a3", "a2"]})]
    )
    a1 = A1Coordinator(chat_model)

    result = await a1.route(message=message)

    assert isinstance(result, A1Decomposition)
    assert len(chat_model.invocations) == 1
    assert {task.target for task in result.sub_tasks} == {
        ActiveSpecialist.ADMIN,
        ActiveSpecialist.TUTOR,
    }
    assert all(task.message == message for task in result.sub_tasks)


async def test_a1_detects_evaluables_as_admin_and_hands_off_from_tutor() -> None:
    a1 = A1Coordinator(FakeToolCallingChatModel([]))

    assert a1.requires_handoff(
        active=ActiveSpecialist.TUTOR,
        message="que evaluables hay? y cuales son los principios de la economia?",
    )


async def test_a1_keeps_heuristics_when_residue_llm_returns_empty() -> None:
    """LLM abstention on a partial heuristic hit must not drop the covered specialist."""
    message = "fecha del parcial y también quiero una clase de economía"
    chat_model = FakeToolCallingChatModel([tool_call("RouteToSpecialists", {"targets": []})])
    a1 = A1Coordinator(chat_model)

    result = await a1.route(message=message)

    assert isinstance(result, A1Decomposition)
    assert [task.target for task in result.sub_tasks] == [ActiveSpecialist.ADMIN]
    assert len(chat_model.invocations) == 1


async def test_a1_empty_targets_is_explicit_boundary_abstention() -> None:
    a1 = A1Coordinator(FakeToolCallingChatModel([tool_call("RouteToSpecialists", {"targets": []})]))

    result = await a1.route(message="No sé cómo expresar lo que necesito")

    assert isinstance(result, A1BoundaryReply)


async def test_a1_uses_first_of_multiple_forced_route_calls() -> None:
    a1 = A1Coordinator(
        FakeToolCallingChatModel(
            [
                tool_calls(
                    ("RouteToSpecialists", {"targets": ["a2"]}),
                    ("RouteToSpecialists", {"targets": ["a3"]}),
                )
            ]
        )
    )

    result = await a1.route(message="Necesito orientación")

    assert isinstance(result, A1Decomposition)
    assert result.proposed_active_specialist is ActiveSpecialist.TUTOR
    assert [task.target for task in result.sub_tasks] == [ActiveSpecialist.TUTOR]


async def test_a1_accepts_llm_subject_choice_from_runtime_candidates() -> None:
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
    chat_model = FakeToolCallingChatModel(
        [tool_call("ChooseSubject", {"subject_id": "structures"})]
    )
    a1 = A1Coordinator(chat_model)

    choice = await a1.interpret_subject_choice(
        message="la que tiene listas y árboles",
        candidates=(algebra, structures),
    )

    assert choice == structures.subject_id
    schema = chat_model.bindings[0][0][0].model_json_schema()
    assert schema["properties"]["subject_id"]["anyOf"][0]["enum"] == [
        "algebra",
        "structures",
    ]
    assert schema["properties"]["subject_id"]["anyOf"][1] == {"type": "null"}


async def test_a1_none_subject_choice_is_explicit_abstention() -> None:
    algebra = make_subject_registration(
        subject_id=SubjectId("algebra"),
        guild_id=GuildId("guild-algebra"),
        display_name=SubjectDisplayName("Algebra"),
    )
    a1 = A1Coordinator(FakeToolCallingChatModel([tool_call("ChooseSubject", {"subject_id": None})]))

    choice = await a1.interpret_subject_choice(
        message="ninguna de esas",
        candidates=(algebra,),
    )

    assert choice is None


async def test_a1_candidate_named_none_is_selectable_and_distinct_from_abstention() -> None:
    none_subject = make_subject_registration(
        subject_id=SubjectId("none"),
        guild_id=GuildId("guild-none"),
        display_name=SubjectDisplayName("Teoría de Tipos"),
    )
    selection_model = FakeToolCallingChatModel([tool_call("ChooseSubject", {"subject_id": "none"})])
    abstention_model = FakeToolCallingChatModel([tool_call("ChooseSubject", {"subject_id": None})])
    selected = A1Coordinator(selection_model)
    abstained = A1Coordinator(abstention_model)

    selection = await selected.interpret_subject_choice(
        message="esa opción",
        candidates=(none_subject,),
    )
    abstention = await abstained.interpret_subject_choice(
        message="ninguna de las candidatas",
        candidates=(none_subject,),
    )

    assert selection == SubjectId("none")
    assert abstention is None
    assert len(selection_model.bindings) == 1
    assert len(abstention_model.bindings) == 1
