"""Behavior tests for the A2 tutor specialist."""

from __future__ import annotations

import json

from discord_bot.application.agents.a2_tutor import (
    NO_MATERIAL_BODY,
    UNAVAILABLE_BODY,
    A2TutorAgent,
)
from discord_bot.domain.models import AssistanceMode, SubjectId, UserId
from discord_bot.domain.ports.llm_client import (
    LlmCompletionRequest,
    LlmCompletionResult,
)
from tests.fakes.kb_store import FakeKbStore
from tests.fakes.llm_client import FakeLLMClient

SUBJECT = SubjectId("algebra")
TEACHER = UserId("teacher-1")


class RecordingLLMClient(FakeLLMClient):
    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.requests: list[LlmCompletionRequest] = []

    async def complete(self, request: LlmCompletionRequest) -> LlmCompletionResult:
        self.requests.append(request)
        return await super().complete(request)


async def seeded_kb() -> FakeKbStore:
    kb = FakeKbStore()
    await kb.add_material(
        subject_id=SUBJECT,
        content_text="Una función es continua cuando su límite coincide con su valor.",
        source_label="apunte-continuidad.md",
        created_by=TEACHER,
    )
    await kb.add_material(
        subject_id=SUBJECT,
        content_text="Guía de series: criterios de convergencia.",
        source_label=None,
        created_by=TEACHER,
    )
    return kb


async def test_theory_answer_grounds_in_kb_and_cites_used_material() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(
        default_response=json.dumps(
            {"handoff": False, "body": "Una función es continua cuando...", "used": [2]}
        )
    )
    tutor = A2TutorAgent(kb_store=kb, llm_client=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.handoff_required is False
    assert reply.body.startswith("Una función es continua cuando...")
    assert "Fuente: KB Store" in reply.body
    assert "apunte-continuidad.md" in reply.body
    assert "material kb-2" not in reply.body
    prompt = llm.requests[0].prompt
    assert "¿Qué es continuidad?" in prompt
    assert "límite coincide con su valor" in prompt


async def test_subject_without_kb_material_gets_explicit_reply_without_sources() -> None:
    llm = RecordingLLMClient(default_response="no debería llamarse")
    tutor = A2TutorAgent(kb_store=FakeKbStore(), llm_client=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == NO_MATERIAL_BODY
    assert "Fuente" not in reply.body
    assert reply.handoff_required is False
    assert llm.requests == []


async def test_non_pedagogical_message_hands_off_to_a1() -> None:
    kb = await seeded_kb()
    llm = FakeLLMClient(default_response=json.dumps({"handoff": True, "body": ""}))
    tutor = A2TutorAgent(kb_store=kb, llm_client=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Cuándo es el parcial?")

    assert reply.handoff_required is True
    assert reply.body == ""


async def test_llm_outage_returns_safe_fallback() -> None:
    kb = await seeded_kb()
    tutor = A2TutorAgent(kb_store=kb, llm_client=FakeLLMClient(unavailable=True))

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body == UNAVAILABLE_BODY
    assert reply.handoff_required is False


async def test_guided_mode_adds_no_final_solution_instruction_to_prompt() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(
        default_response=json.dumps({"handoff": False, "body": "Pista: mirá el límite."})
    )
    tutor = A2TutorAgent(kb_store=kb, llm_client=llm)

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="¿Me resolvés el ejercicio 3?",
        assistance_mode=AssistanceMode.GUIDED_ONLY,
    )

    system = llm.requests[0].system or ""
    assert "MODO GUIADO" in system
    assert reply.requested_assistance_mode is AssistanceMode.GUIDED_ONLY


async def test_refuse_solution_mode_instructs_refusal_with_single_hint() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(
        default_response=json.dumps({"handoff": False, "body": "No puedo darte la solución."})
    )
    tutor = A2TutorAgent(kb_store=kb, llm_client=llm)

    reply = await tutor.handle(
        subject_id=SUBJECT,
        message="dame la solución completa",
        assistance_mode=AssistanceMode.REFUSE_SOLUTION,
    )

    system = llm.requests[0].system or ""
    assert "MODO RESTRINGIDO" in system
    assert "UNA pista" in system
    assert reply.requested_assistance_mode is AssistanceMode.REFUSE_SOLUTION


async def test_normal_mode_keeps_base_prompt() -> None:
    kb = await seeded_kb()
    llm = RecordingLLMClient(
        default_response=json.dumps({"handoff": False, "body": "Explicación."})
    )
    tutor = A2TutorAgent(kb_store=kb, llm_client=llm)

    await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    system = llm.requests[0].system or ""
    assert "MODO GUIADO" not in system
    assert "MODO RESTRINGIDO" not in system


async def test_plain_text_completion_is_used_as_body_with_all_provided_sources() -> None:
    kb = await seeded_kb()
    llm = FakeLLMClient(default_response="La continuidad se estudia con límites.")
    tutor = A2TutorAgent(kb_store=kb, llm_client=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.body.startswith("La continuidad se estudia con límites.")
    assert "Fuente: KB Store" in reply.body
    assert "apunte-continuidad.md" in reply.body


async def test_a2_proposes_minimal_memory_topic() -> None:
    kb = await seeded_kb()
    llm = FakeLLMClient(
        default_response=json.dumps(
            {"handoff": False, "body": "Explicación.", "topic": "continuidad de funciones"}
        )
    )
    tutor = A2TutorAgent(kb_store=kb, llm_client=llm)

    reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

    assert reply.proposed_memory_topic == "continuidad de funciones"


async def test_a2_drops_code_looking_or_overlong_topics() -> None:
    kb = await seeded_kb()
    for bad_topic in ("def f():\n    return 1", "```python```", "x" * 200):
        llm = FakeLLMClient(
            default_response=json.dumps(
                {"handoff": False, "body": "Explicación.", "topic": bad_topic}
            )
        )
        tutor = A2TutorAgent(kb_store=kb, llm_client=llm)

        reply = await tutor.handle(subject_id=SUBJECT, message="¿Qué es continuidad?")

        assert reply.proposed_memory_topic is None
