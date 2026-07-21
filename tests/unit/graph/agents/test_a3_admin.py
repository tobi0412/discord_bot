"""Behavior tests for A3 administrative orientation."""

from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver

from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
)
from discord_bot.domain.models import (
    AssistanceMode,
    SourceVersion,
    SubjectId,
)
from discord_bot.graph.agents.a3_admin import A3AdminAgent, build_a3_graph
from discord_bot.graph.agents.a3_admin.prompts import A3_HUMAN_REFERRAL
from tests.fakes.chat_model import FakeToolCallingChatModel, tool_call, tool_calls
from tests.fakes.config_store import FakeConfigStore

SUBJECT = SubjectId("algebra")
SOURCE_VERSION = SourceVersion("v1")


def _agent(
    config_store: FakeConfigStore,
    chat_model: FakeToolCallingChatModel | None = None,
) -> A3AdminAgent:
    return A3AdminAgent(
        config_store=config_store,
        chat_model=chat_model
        or FakeToolCallingChatModel([tool_call("get_config_field", {"field": "dates"})]),
    )


def test_a3_subgraph_has_explicit_model_tool_collect_loop() -> None:
    graph = build_a3_graph(InMemorySaver()).get_graph()

    assert {"a3_model", "a3_tools", "a3_collect", "a3_render"} <= set(graph.nodes)
    edges = {(edge.source, edge.target) for edge in graph.edges}
    assert {
        ("__start__", "a3_model"),
        ("a3_model", "a3_tools"),
        ("a3_tools", "a3_collect"),
        ("a3_collect", "a3_model"),
        ("a3_collect", "a3_render"),
        ("a3_render", "__end__"),
    } <= edges


async def test_a3_answers_found_admin_field_with_final_citation() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="El parcial es el 15/08.",
        source_version=SOURCE_VERSION,
    )

    reply = await _agent(config_store).handle(
        subject_id=SUBJECT,
        message="¿Cuándo es el parcial?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "Información publicada para la cursada:\n"
        "El parcial es el 15/08.\n\n"
        "Fuente: Config Store / dates / versión v1"
    )


async def test_a3_missing_config_field_returns_not_available_with_human_referral() -> None:
    reply = await _agent(FakeConfigStore()).handle(
        subject_id=SUBJECT,
        message="¿Cuándo es el parcial?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        f"No tengo esa información administrativa publicada disponible.\n{A3_HUMAN_REFERRAL}"
    )


async def test_a3_specific_date_topic_missing_from_dates_field_returns_unavailable() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 20/09. Segundo parcial: 20/11.",
        source_version=SOURCE_VERSION,
    )

    reply = await _agent(config_store).handle(
        subject_id=SUBJECT,
        message="¿Cuándo es el recuperatorio?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        f"No tengo esa información administrativa publicada disponible.\n{A3_HUMAN_REFERRAL}"
    )


async def test_a3_specific_date_topic_present_in_dates_field_returns_published_value() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 20/09. Recuperatorio: 25/11.",
        source_version=SOURCE_VERSION,
    )

    reply = await _agent(config_store).handle(
        subject_id=SUBJECT,
        message="¿Cuándo es el recuperatorio?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "Información publicada para la cursada:\n"
        "Primer parcial: 20/09. Recuperatorio: 25/11.\n\n"
        "Fuente: Config Store / dates / versión v1"
    )


async def test_a3_maps_general_rule_questions_deterministically() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.RULES,
        value="Se aprueba con 6 o más y asistencia suficiente.",
        source_version=SOURCE_VERSION,
    )

    reply = await _agent(
        config_store,
        FakeToolCallingChatModel([tool_call("get_config_field", {"field": "rules"})]),
    ).handle(
        subject_id=SUBJECT,
        message="¿Cuál es la regla de aprobación?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "Información publicada para la cursada:\n"
        "Se aprueba con 6 o más y asistencia suficiente.\n\n"
        "Fuente: Config Store / rules / versión v1"
    )


async def test_a3_personal_admin_case_is_referral_only() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.RULES,
        value="Los certificados se presentan por mesa de entradas.",
        source_version=SOURCE_VERSION,
    )

    reply = await _agent(config_store).handle(
        subject_id=SUBJECT,
        message="Tengo certificado médico, ¿me justifican la falta?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "No puedo decidir casos administrativos personales ni validar elegibilidad individual.\n"
        f"{A3_HUMAN_REFERRAL}"
    )
    assert "mesa de entradas" not in reply.body


async def test_a3_pedagogical_justification_question_hands_off() -> None:
    reply = await _agent(
        FakeConfigStore(),
        FakeToolCallingChatModel([tool_call("defer_admin", {"reason": "out_of_scope"})]),
    ).handle(
        subject_id=SUBJECT,
        message="¿Cómo justifico este paso de la derivada?",
    )

    assert reply.handoff_required is True
    assert reply.body == ""


async def test_a3_uses_llm_fallback_for_personal_admin_case() -> None:
    chat_model = FakeToolCallingChatModel(
        [tool_call("defer_admin", {"reason": "personal_admin_case"})]
    )

    reply = await _agent(FakeConfigStore(), chat_model).handle(
        subject_id=SUBJECT,
        message="Mi situación es rara, ¿puedo rendir igual?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "No puedo decidir casos administrativos personales ni validar elegibilidad individual.\n"
        f"{A3_HUMAN_REFERRAL}"
    )


async def test_a3_uses_llm_fallback_for_structured_classification_only() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.MODALITY,
        value="La cursada es presencial con campus virtual de apoyo.",
        source_version=SOURCE_VERSION,
    )
    chat_model = FakeToolCallingChatModel([tool_call("get_config_field", {"field": "modality"})])

    reply = await _agent(config_store, chat_model).handle(
        subject_id=SUBJECT,
        message="¿Cómo se cursa esta materia?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "Información publicada para la cursada:\n"
        "La cursada es presencial con campus virtual de apoyo.\n\n"
        "Fuente: Config Store / modality / versión v1"
    )


async def test_a3_formats_active_evaluables_as_published_information() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(
            ActiveEvaluable(
                label="TP1",
                assistance_mode_floor=AssistanceMode.GUIDED_ONLY,
            ),
        ),
        source_version=SOURCE_VERSION,
    )

    reply = await _agent(
        config_store,
        FakeToolCallingChatModel([tool_call("get_config_field", {"field": "active_evaluables"})]),
    ).handle(
        subject_id=SUBJECT,
        message="¿Hay TP activo?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "Información publicada para la cursada:\n"
        "Evaluables activos: TP1.\n\n"
        "Fuente: Config Store / active_evaluables / versión v1"
    )


async def test_a3_unknown_admin_request_returns_unavailable_with_human_referral() -> None:
    chat_model = FakeToolCallingChatModel([tool_call("defer_admin", {"reason": "unknown"})])

    reply = await _agent(FakeConfigStore(), chat_model).handle(
        subject_id=SUBJECT,
        message="Necesito información administrativa de la cursada",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        f"No tengo esa información administrativa publicada disponible.\n{A3_HUMAN_REFERRAL}"
    )


async def test_a3_out_of_scope_returns_empty_handoff() -> None:
    chat_model = FakeToolCallingChatModel([tool_call("defer_admin", {"reason": "out_of_scope"})])

    reply = await _agent(FakeConfigStore(), chat_model).handle(
        subject_id=SUBJECT,
        message="¿Me explicás derivadas?",
    )

    assert reply.handoff_required is True
    assert reply.body == ""


async def test_a3_mixed_message_does_not_empty_handoff_on_out_of_scope_defer() -> None:
    """Admin signals must still produce a publishable A3 fragment on mixed turns.

    When the model wrongly defers out_of_scope because pedagogy is also present,
    A3 retries once so it can choose the right Config Store field — not silence
    and not hard-code dates.
    """
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 15/08.",
        source_version=SOURCE_VERSION,
    )
    chat_model = FakeToolCallingChatModel(
        [
            tool_call("defer_admin", {"reason": "out_of_scope"}),
            tool_call("get_config_field", {"field": "dates"}),
        ]
    )

    reply = await _agent(config_store, chat_model).handle(
        subject_id=SUBJECT,
        message=("cual es la fecha primer parcial y significado de la economia"),
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "Información publicada para la cursada:\n"
        "Primer parcial: 15/08.\n\n"
        "Fuente: Config Store / dates / versión v1"
    )


async def test_a3_mixed_message_retry_can_choose_modality_not_dates() -> None:
    """Recovery from mixed-turn defer must follow the model's field choice."""
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.MODALITY,
        value="La cursada es presencial.",
        source_version=SOURCE_VERSION,
    )
    chat_model = FakeToolCallingChatModel(
        [
            tool_call("defer_admin", {"reason": "out_of_scope"}),
            tool_call("get_config_field", {"field": "modality"}),
        ]
    )

    reply = await _agent(config_store, chat_model).handle(
        subject_id=SUBJECT,
        message="cuál es la modalidad y explicame qué es una derivada",
    )

    assert reply.handoff_required is False
    assert "presencial" in reply.body
    assert "Config Store / modality" in reply.body
    assert "parcial" not in reply.body.casefold()


async def test_a3_ignores_unrequested_fields_on_date_question() -> None:
    """Date questions must not dump unrelated missing rules noise."""
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Parcial 1: 30-set",
        source_version=SOURCE_VERSION,
    )
    chat_model = FakeToolCallingChatModel(
        [
            tool_calls(
                ("get_config_field", {"field": "dates"}),
                ("get_config_field", {"field": "rules"}),
            ),
        ]
    )

    reply = await _agent(config_store, chat_model).handle(
        subject_id=SUBJECT,
        message="fecha primer parcial? cuales son los principios de la economia",
    )

    assert reply.handoff_required is False
    assert "Parcial 1: 30-set" in reply.body
    assert "rules" not in reply.body.casefold()
    assert A3_HUMAN_REFERRAL not in reply.body


async def test_a3_answers_multiple_fields_with_deterministic_provenance() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="El parcial es el 15/08.",
        source_version=SourceVersion("dates-v2"),
    )
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.MODALITY,
        value="La cursada es presencial.",
        source_version=SourceVersion("modality-v4"),
    )
    chat_model = FakeToolCallingChatModel(
        [
            tool_calls(
                ("get_config_field", {"field": "dates"}),
                ("get_config_field", {"field": "modality"}),
            ),
        ]
    )

    reply = await _agent(config_store, chat_model).handle(
        subject_id=SUBJECT,
        message="¿Cuándo es el parcial y cuál es la modalidad?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "Información publicada para la cursada:\n"
        "El parcial es el 15/08.\n"
        "Fuente: Config Store / dates / versión dates-v2\n\n"
        "La cursada es presencial.\n"
        "Fuente: Config Store / modality / versión modality-v4"
    )
    assert [tool_choice for _, tool_choice in chat_model.bindings] == [
        "required",
        "auto",
    ]


async def test_a3_read_loop_never_executes_more_than_four_field_calls() -> None:
    config_store = FakeConfigStore()
    chat_model = FakeToolCallingChatModel(
        [
            tool_calls(
                ("get_config_field", {"field": "dates"}),
                ("get_config_field", {"field": "rules"}),
                ("get_config_field", {"field": "modality"}),
                ("get_config_field", {"field": "active_evaluables"}),
                ("get_config_field", {"field": "dates"}),
            )
        ]
    )

    await _agent(config_store, chat_model).handle(
        subject_id=SUBJECT,
        message="Dame toda la información administrativa",
    )

    assert config_store.requests == [
        (SUBJECT, ConfigStoreField.DATES),
        (SUBJECT, ConfigStoreField.RULES),
        (SUBJECT, ConfigStoreField.MODALITY),
        (SUBJECT, ConfigStoreField.ACTIVE_EVALUABLES),
    ]


async def test_a3_deduplicates_fields_already_read_and_repeated_in_one_batch() -> None:
    config_store = FakeConfigStore()
    chat_model = FakeToolCallingChatModel(
        [
            tool_call("get_config_field", {"field": "dates"}),
            tool_calls(
                ("get_config_field", {"field": "dates"}),
                ("get_config_field", {"field": "modality"}),
                ("get_config_field", {"field": "modality"}),
            ),
        ]
    )

    await _agent(config_store, chat_model).handle(
        subject_id=SUBJECT,
        message="¿Cuándo es el parcial y cuál es la modalidad?",
    )

    assert config_store.requests == [
        (SUBJECT, ConfigStoreField.DATES),
        (SUBJECT, ConfigStoreField.MODALITY),
    ]
