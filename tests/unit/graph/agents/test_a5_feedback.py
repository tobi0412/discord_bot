"""Behavior tests for the A5 feedback specialist and digest builder."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from langgraph.checkpoint.memory import InMemorySaver

from discord_bot.application.feedback_digest import FeedbackDigestService
from discord_bot.domain.feedback import FeedbackAxis, feedback_excerpt
from discord_bot.domain.models import (
    CrisisLevel,
    SubjectId,
)
from discord_bot.graph.agents.a5_feedback import (
    FEEDBACK_STORED_BODY,
    FEEDBACK_UNAVAILABLE_BODY,
    HOSTILE_FEEDBACK_BODY,
    A5FeedbackAgent,
    build_a5_graph,
)
from discord_bot.graph.agents.a5_feedback.state import A5Context
from tests.fakes.chat_model import FakeToolCallingChatModel, tool_call, tool_calls
from tests.fakes.feedback_store import FakeFeedbackStore
from tests.fakes.hostile_feedback_escalation import FakeHostileFeedbackEscalation
from tests.fakes.safety_classifier import FakeSafetyClassifier

SUBJECT = SubjectId("algebra")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)


def classification(*segments: tuple[str, str], hostile: bool = False):
    return tool_call(
        "ClassifyFeedback",
        {
            "segments": [{"axis": axis, "body": body} for axis, body in segments],
            "hostile": hostile,
        },
    )


def not_feedback(*, hostile: bool = False):
    return tool_call("ClassifyFeedback", {"segments": [], "hostile": hostile})


def _agent(
    *,
    store: FakeFeedbackStore | None = None,
    chat_model: FakeToolCallingChatModel | None = None,
    safety: FakeSafetyClassifier | None = None,
    hostile_escalation: FakeHostileFeedbackEscalation | None = None,
) -> A5FeedbackAgent:
    return A5FeedbackAgent(
        feedback_store=store or FakeFeedbackStore(),
        chat_model=chat_model
        or FakeToolCallingChatModel([classification(("cursada", "muy buena cursada"))]),
        safety_classifier=safety or FakeSafetyClassifier(),
        hostile_escalation=hostile_escalation,
    )


def test_feedback_excerpt_requires_verbatim_substring() -> None:
    message = "El material es básico. El asistente no ayuda."
    assert feedback_excerpt(message=message, excerpt="El material es básico.") == (
        "El material es básico."
    )
    assert feedback_excerpt(message=message, excerpt="  El asistente no ayuda.  ") == (
        "El asistente no ayuda."
    )
    assert feedback_excerpt(message=message, excerpt="texto inventado") is None
    assert feedback_excerpt(message=message, excerpt="   ") is None


def test_a5_graph_has_visible_linear_feedback_flow() -> None:
    graph = build_a5_graph(InMemorySaver()).get_graph()

    assert {"a5_normalize", "a5_classify", "a5_store_or_reject"} <= set(graph.nodes)
    edges = {(edge.source, edge.target) for edge in graph.edges}
    assert edges == {
        ("__start__", "a5_normalize"),
        ("a5_normalize", "a5_classify"),
        ("a5_classify", "a5_store_or_reject"),
        ("a5_store_or_reject", "__end__"),
    }


async def test_a5_checkpointed_graph_clears_prior_turn_reply() -> None:
    store = FakeFeedbackStore()
    model = FakeToolCallingChatModel(
        [
            classification(("material", "faltan ejemplos")),
            not_feedback(),
        ]
    )
    graph = build_a5_graph(InMemorySaver())
    context = A5Context(
        subject_id=SUBJECT,
        feedback_store=store,
        chat_model=model,
        safety_classifier=FakeSafetyClassifier(),
    )
    config = {"configurable": {"thread_id": "a5-two-turns"}}

    first = await graph.ainvoke(
        {"message": "/feedback faltan ejemplos"},
        context=context,
        config=config,
    )
    second = await graph.ainvoke(
        {"message": "¿Cuándo es el parcial?"},
        context=context,
        config=config,
    )

    assert first["reply"].body == FEEDBACK_STORED_BODY
    assert second["reply"].handoff_required is True
    assert len(store.entries) == 1


async def test_feedback_is_stored_anonymized_by_axis_with_confirmation() -> None:
    store = FakeFeedbackStore()
    body = "los apuntes de la unidad 2 están desactualizados"
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel([classification(("material", body))]),
    )

    reply = await agent.handle(
        subject_id=SUBJECT,
        message=f"/feedback {body}",
    )

    assert reply.handoff_required is False
    assert reply.body == FEEDBACK_STORED_BODY
    assert len(store.entries) == 1
    entry = store.entries[0]
    assert entry.axis is FeedbackAxis.MATERIAL
    assert entry.body == body
    assert entry.hostile is False


async def test_multi_axis_feedback_stores_split_excerpts_per_axis() -> None:
    store = FakeFeedbackStore()
    material = "El material de estudio es muy basico y muchas cosas se contradicen."
    asistente = "El asistente no ayuda."
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel(
            [classification(("material", material), ("asistente", asistente))]
        ),
    )

    reply = await agent.handle(
        subject_id=SUBJECT,
        message=f"/feedback {material} {asistente}",
    )

    assert reply.body == FEEDBACK_STORED_BODY
    assert len(store.entries) == 2
    by_axis = {entry.axis: entry.body for entry in store.entries}
    assert by_axis == {
        FeedbackAxis.MATERIAL: material,
        FeedbackAxis.ASISTENTE: asistente,
    }


async def test_invented_excerpt_fails_closed_without_storing() -> None:
    store = FakeFeedbackStore()
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel(
            [classification(("material", "texto que el estudiante no escribió"))]
        ),
    )

    reply = await agent.handle(
        subject_id=SUBJECT,
        message="/feedback los apuntes están desactualizados",
    )

    assert reply.body == FEEDBACK_UNAVAILABLE_BODY
    assert store.entries == []


async def test_non_feedback_message_hands_off() -> None:
    store = FakeFeedbackStore()
    chat_model = FakeToolCallingChatModel([not_feedback()])
    agent = _agent(
        store=store,
        chat_model=chat_model,
    )

    reply = await agent.handle(subject_id=SUBJECT, message="¿Cuándo es el parcial?")

    assert reply.handoff_required is True
    assert store.entries == []
    assert chat_model.bindings[0][1] == "any"


async def test_explicit_non_feedback_abstention_does_not_store() -> None:
    store = FakeFeedbackStore()
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel([not_feedback()]),
    )

    reply = await agent.handle(subject_id=SUBJECT, message="/feedback todo muy bien")

    assert reply.handoff_required is False
    assert store.entries == []


async def test_explicit_malformed_tool_call_never_defaults_or_stores() -> None:
    store = FakeFeedbackStore()
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel(
            [
                tool_call(
                    "ClassifyFeedback",
                    {
                        "segments": [{"axis": "invalid", "body": "todo muy bien"}],
                        "hostile": False,
                    },
                )
            ]
        ),
    )

    reply = await agent.handle(subject_id=SUBJECT, message="/feedback todo muy bien")

    assert reply.body == FEEDBACK_UNAVAILABLE_BODY
    assert store.entries == []


async def test_feedback_uses_first_of_multiple_forced_tool_calls() -> None:
    store = FakeFeedbackStore()
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel(
            [
                tool_calls(
                    (
                        "ClassifyFeedback",
                        {
                            "segments": [{"axis": "cursada", "body": "todo muy bien"}],
                            "hostile": False,
                        },
                    ),
                    (
                        "ClassifyFeedback",
                        {
                            "segments": [{"axis": "material", "body": "todo muy bien"}],
                            "hostile": False,
                        },
                    ),
                )
            ]
        ),
    )

    reply = await agent.handle(subject_id=SUBJECT, message="/feedback todo muy bien")

    assert reply.body == FEEDBACK_STORED_BODY
    assert len(store.entries) == 1
    assert store.entries[0].axis is FeedbackAxis.CURSADA


async def test_hostile_feedback_is_flagged_and_gets_boundary_reply() -> None:
    store = FakeFeedbackStore()
    escalation = FakeHostileFeedbackEscalation()
    body = "el profesor es un inútil"
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel([classification(("cursada", body), hostile=True)]),
        hostile_escalation=escalation,
    )

    reply = await agent.handle(subject_id=SUBJECT, message=f"/feedback {body}")

    assert reply.body == HOSTILE_FEEDBACK_BODY
    assert len(store.entries) == 1
    assert store.entries[0].hostile is True
    assert len(escalation.notices) == 1
    assert escalation.notices[0].subject_id == SUBJECT
    assert escalation.notices[0].excerpts == ((FeedbackAxis.CURSADA, body),)


async def test_hostile_escalation_failure_still_returns_boundary_reply() -> None:
    store = FakeFeedbackStore()
    escalation = FakeHostileFeedbackEscalation(unavailable=True)
    body = "ataque personal extremo"
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel([classification(("asistente", body), hostile=True)]),
        hostile_escalation=escalation,
    )

    reply = await agent.handle(subject_id=SUBJECT, message=f"/feedback {body}")

    assert reply.body == HOSTILE_FEEDBACK_BODY
    assert store.entries[0].hostile is True
    assert len(escalation.notices) == 1


async def test_non_hostile_feedback_does_not_notify_authority() -> None:
    store = FakeFeedbackStore()
    escalation = FakeHostileFeedbackEscalation()
    body = "muy buena cursada"
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel([classification(("cursada", body))]),
        hostile_escalation=escalation,
    )

    reply = await agent.handle(subject_id=SUBJECT, message=f"/feedback {body}")

    assert reply.body == FEEDBACK_STORED_BODY
    assert escalation.notices == []


async def test_store_outage_fails_closed_with_retry_reply() -> None:
    body = "muy buena cursada"
    agent = _agent(
        store=FakeFeedbackStore(unavailable=True),
        chat_model=FakeToolCallingChatModel([classification(("cursada", body))]),
    )

    reply = await agent.handle(subject_id=SUBJECT, message=f"/feedback {body}")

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


async def test_distress_classification_still_stores_split_feedback() -> None:
    store = FakeFeedbackStore()
    material = "El material de estudio es muy basico y muchas cosas se contradicen."
    asistente = "El asistente no ayuda."
    agent = _agent(
        store=store,
        chat_model=FakeToolCallingChatModel(
            [classification(("material", material), ("asistente", asistente))]
        ),
        safety=FakeSafetyClassifier(crisis_level=CrisisLevel.DISTRESS),
    )

    reply = await agent.handle(
        subject_id=SUBJECT,
        message=f"/feedback {material} {asistente}",
    )

    assert reply.body == FEEDBACK_STORED_BODY
    assert {entry.axis: entry.body for entry in store.entries} == {
        FeedbackAxis.MATERIAL: material,
        FeedbackAxis.ASISTENTE: asistente,
    }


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

    assert "cursada" in digest.body and "N=2" in digest.body
    assert "asistente" in digest.body and "N=1" in digest.body
    assert "El ritmo es muy rápido." in digest.body
    assert "insulto agresivo" not in digest.body
    assert "1 mensaje" in digest.body  # moderation note
    assert "material" in digest.body and "N=0" in digest.body
    assert digest.embed.title is not None
    assert "<t:1782864000:D> a <t:1783468800:D>" in digest.embed.title
    assert digest.embed.description is not None
    assert "Anónimo" in digest.embed.description
    assert {field.name for field in digest.embed.fields} == {
        "cursada (N=2)",
        "material (N=0)",
        "asistente (N=1)",
    }
    assert digest.embed.footer is not None
    assert "1 mensaje" in digest.embed.footer


async def test_digest_with_no_entries_reports_empty_period() -> None:
    service = FeedbackDigestService(feedback_store=FakeFeedbackStore(), now=lambda: NOW)

    digest = await service.build(subject_id=SUBJECT)

    assert "Sin feedback" in digest.body
    assert "<t:1782864000:D> a <t:1783468800:D>" in digest.body
    assert digest.embed.description is not None
    assert "Sin feedback" in digest.embed.description
    assert digest.embed.footer is None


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

    assert "feedback viejo" not in digest.body
    assert "Sin feedback" in digest.body
