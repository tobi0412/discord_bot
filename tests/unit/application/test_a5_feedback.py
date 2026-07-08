"""Behavior tests for the A5 feedback specialist and digest builder."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from discord_bot.application.agents.a5_feedback import (
    FEEDBACK_STORED_BODY,
    FEEDBACK_UNAVAILABLE_BODY,
    HOSTILE_FEEDBACK_BODY,
    A5FeedbackAgent,
)
from discord_bot.application.feedback_digest import FeedbackDigestService
from discord_bot.domain.models import CrisisLevel, FeedbackAxis, SubjectId
from tests.fakes.feedback_store import FakeFeedbackStore
from tests.fakes.llm_client import FakeLLMClient
from tests.fakes.safety_classifier import FakeSafetyClassifier

SUBJECT = SubjectId("algebra")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)


def classification(axis: str, *, hostile: bool = False) -> str:
    return json.dumps({"axis": axis, "hostile": hostile})


def _agent(
    *,
    store: FakeFeedbackStore | None = None,
    llm: FakeLLMClient | None = None,
    safety: FakeSafetyClassifier | None = None,
) -> A5FeedbackAgent:
    return A5FeedbackAgent(
        feedback_store=store or FakeFeedbackStore(),
        llm_client=llm or FakeLLMClient(default_response=classification("cursada")),
        safety_classifier=safety or FakeSafetyClassifier(),
    )


async def test_feedback_is_stored_anonymized_by_axis_with_confirmation() -> None:
    store = FakeFeedbackStore()
    agent = _agent(
        store=store,
        llm=FakeLLMClient(default_response=classification("material")),
    )

    reply = await agent.handle(
        subject_id=SUBJECT,
        message="/feedback los apuntes de la unidad 2 están desactualizados",
    )

    assert reply.handoff_required is False
    assert reply.body == FEEDBACK_STORED_BODY
    assert len(store.entries) == 1
    entry = store.entries[0]
    assert entry.axis is FeedbackAxis.MATERIAL
    assert entry.body == "los apuntes de la unidad 2 están desactualizados"
    assert entry.hostile is False


async def test_non_feedback_message_hands_off() -> None:
    store = FakeFeedbackStore()
    agent = _agent(
        store=store,
        llm=FakeLLMClient(default_response=classification("none")),
    )

    reply = await agent.handle(subject_id=SUBJECT, message="¿Cuándo es el parcial?")

    assert reply.handoff_required is True
    assert store.entries == []


async def test_explicit_feedback_command_defaults_axis_when_unclear() -> None:
    store = FakeFeedbackStore()
    agent = _agent(
        store=store,
        llm=FakeLLMClient(default_response=classification("none")),
    )

    reply = await agent.handle(subject_id=SUBJECT, message="/feedback todo muy bien")

    assert reply.handoff_required is False
    assert len(store.entries) == 1
    assert store.entries[0].axis is FeedbackAxis.CURSADA


async def test_hostile_feedback_is_flagged_and_gets_boundary_reply() -> None:
    store = FakeFeedbackStore()
    agent = _agent(
        store=store,
        llm=FakeLLMClient(default_response=classification("cursada", hostile=True)),
    )

    reply = await agent.handle(subject_id=SUBJECT, message="/feedback el profesor es un inútil")

    assert reply.body == HOSTILE_FEEDBACK_BODY
    assert len(store.entries) == 1
    assert store.entries[0].hostile is True


async def test_store_outage_fails_closed_with_retry_reply() -> None:
    agent = _agent(
        store=FakeFeedbackStore(unavailable=True),
        llm=FakeLLMClient(default_response=classification("cursada")),
    )

    reply = await agent.handle(subject_id=SUBJECT, message="/feedback muy buena cursada")

    assert reply.body == FEEDBACK_UNAVAILABLE_BODY
    assert reply.handoff_required is False


async def test_safety_outage_blocks_feedback_storage() -> None:
    store = FakeFeedbackStore()
    agent = _agent(store=store, safety=FakeSafetyClassifier(unavailable=True))

    reply = await agent.handle(subject_id=SUBJECT, message="/feedback muy buena cursada")

    assert reply.body == FEEDBACK_UNAVAILABLE_BODY
    assert store.entries == []


async def test_crisis_classification_blocks_feedback_storage() -> None:
    store = FakeFeedbackStore()
    agent = _agent(
        store=store,
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.SELF_HARM_EXPLICIT),
    )

    reply = await agent.handle(subject_id=SUBJECT, message="/feedback me quiero morir")

    assert reply.body == FEEDBACK_UNAVAILABLE_BODY
    assert store.entries == []


async def test_digest_aggregates_by_axis_and_excludes_hostile_entries() -> None:
    store = FakeFeedbackStore()
    await store.add_entry(
        subject_id=SUBJECT,
        axis=FeedbackAxis.CURSADA,
        body="El ritmo es muy rápido.",
        hostile=False,
    )
    await store.add_entry(
        subject_id=SUBJECT,
        axis=FeedbackAxis.CURSADA,
        body="Las clases están bien organizadas.",
        hostile=False,
    )
    await store.add_entry(
        subject_id=SUBJECT,
        axis=FeedbackAxis.ASISTENTE,
        body="El bot no entiende preguntas de práctica.",
        hostile=False,
    )
    await store.add_entry(
        subject_id=SUBJECT,
        axis=FeedbackAxis.CURSADA,
        body="insulto agresivo",
        hostile=True,
    )
    service = FeedbackDigestService(feedback_store=store, now=lambda: NOW)

    digest = await service.build(subject_id=SUBJECT)

    assert "cursada" in digest and "N=2" in digest
    assert "asistente" in digest and "N=1" in digest
    assert "El ritmo es muy rápido." in digest
    assert "insulto agresivo" not in digest
    assert "1 mensaje" in digest  # moderation note
    assert "material" in digest and "N=0" in digest


async def test_digest_with_no_entries_reports_empty_period() -> None:
    service = FeedbackDigestService(feedback_store=FakeFeedbackStore(), now=lambda: NOW)

    digest = await service.build(subject_id=SUBJECT)

    assert "Sin feedback" in digest


async def test_digest_window_excludes_older_entries() -> None:
    store = FakeFeedbackStore(now=NOW - timedelta(days=10))
    await store.add_entry(
        subject_id=SUBJECT,
        axis=FeedbackAxis.CURSADA,
        body="feedback viejo",
        hostile=False,
    )
    service = FeedbackDigestService(feedback_store=store, now=lambda: NOW)

    digest = await service.build(subject_id=SUBJECT)

    assert "feedback viejo" not in digest
    assert "Sin feedback" in digest
