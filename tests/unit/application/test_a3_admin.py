"""Behavior tests for A3 administrative orientation."""

from __future__ import annotations

from discord_bot.application.agents.a3_admin import A3AdminAgent
from discord_bot.domain.models import (
    ActiveEvaluable,
    AssistanceMode,
    ConfigStoreField,
    SourceVersion,
    SubjectId,
)
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.llm_client import FakeLLMClient

SUBJECT = SubjectId("algebra")
SOURCE_VERSION = SourceVersion("v1")
HUMAN_REFERRAL = "consultá el canal de docentes"


def _agent(config_store: FakeConfigStore, llm: FakeLLMClient | None = None) -> A3AdminAgent:
    return A3AdminAgent(
        config_store=config_store,
        llm_client=llm or FakeLLMClient(),
        human_referral=HUMAN_REFERRAL,
    )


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
        f"No tengo esa información administrativa publicada disponible.\n{HUMAN_REFERRAL}"
    )


async def test_a3_maps_general_rule_questions_deterministically() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.RULES,
        value="Se aprueba con 6 o más y asistencia suficiente.",
        source_version=SOURCE_VERSION,
    )

    reply = await _agent(config_store).handle(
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
        f"{HUMAN_REFERRAL}"
    )
    assert "mesa de entradas" not in reply.body


async def test_a3_pedagogical_justification_question_hands_off() -> None:
    reply = await _agent(
        FakeConfigStore(),
        FakeLLMClient(default_response='{"category": "out_of_scope"}'),
    ).handle(
        subject_id=SUBJECT,
        message="¿Cómo justifico este paso de la derivada?",
    )

    assert reply.handoff_required is True
    assert reply.body == ""


async def test_a3_uses_llm_fallback_for_personal_admin_case() -> None:
    llm = FakeLLMClient(default_response='{"category": "personal_admin_case"}')

    reply = await _agent(FakeConfigStore(), llm).handle(
        subject_id=SUBJECT,
        message="Mi situación es rara, ¿puedo rendir igual?",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        "No puedo decidir casos administrativos personales ni validar elegibilidad individual.\n"
        f"{HUMAN_REFERRAL}"
    )


async def test_a3_uses_llm_fallback_for_structured_classification_only() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.MODALITY,
        value="La cursada es presencial con campus virtual de apoyo.",
        source_version=SOURCE_VERSION,
    )
    llm = FakeLLMClient(default_response='{"category": "modality"}')

    reply = await _agent(config_store, llm).handle(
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

    reply = await _agent(config_store).handle(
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
    llm = FakeLLMClient(default_response='{"category": "unknown"}')

    reply = await _agent(FakeConfigStore(), llm).handle(
        subject_id=SUBJECT,
        message="Necesito información administrativa de la cursada",
    )

    assert reply.handoff_required is False
    assert reply.body == (
        f"No tengo esa información administrativa publicada disponible.\n{HUMAN_REFERRAL}"
    )


async def test_a3_out_of_scope_returns_empty_handoff() -> None:
    llm = FakeLLMClient(default_response='{"category": "out_of_scope"}')

    reply = await _agent(FakeConfigStore(), llm).handle(
        subject_id=SUBJECT,
        message="¿Me explicás derivadas?",
    )

    assert reply.handoff_required is True
    assert reply.body == ""
