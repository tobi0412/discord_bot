"""LangSmith metadata stays scalar, allowlisted, and content-free."""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field

import pytest

from discord_bot.domain.crisis import CrisisEscalationCompleted
from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    CrisisThreadRef,
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatchFailed,
    OutboundDispatchUnavailable,
)
from discord_bot.graph import langsmith_observability
from discord_bot.graph.langsmith_observability import (
    ObservabilityOutcome,
    ObservabilityRoutingKind,
    attach_run_metadata,
)
from discord_bot.graph.pipeline.turn_graph import (
    _crisis_observability_outcome,
    _publish_observability_outcome,
)
from discord_bot.graph.publishing.publish_fragment import (
    PublishFragmentDelivered,
    PublishFragmentDeliveryFailed,
    PublishFragmentPolicyBlocked,
)


@dataclass
class _FakeRunTree:
    metadata: dict[str, object] = field(default_factory=dict)

    def add_metadata(self, metadata: dict[str, object]) -> None:
        self.metadata.update(metadata)


def test_attach_run_metadata_emits_only_allowlisted_scalar_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = _FakeRunTree()
    monkeypatch.setattr(langsmith_observability, "get_current_run_tree", lambda: run)

    attach_run_metadata(
        subject_id=SubjectId("algebra"),
        user_id=UserId("student-1"),
        origin_visibility=OriginVisibility.DM,
        assistance_mode=AssistanceMode.GUIDED_ONLY,
        outcome=ObservabilityOutcome.BLOCKED,
        crisis_level=CrisisLevel.SELF_HARM_AMBIGUOUS,
        agent_id="a2",
        routing_kind=ObservabilityRoutingKind.DECOMPOSITION,
        specialist_targets="a2,a3",
        citation_count=1,
        critique_passed=True,
        config_fields_read="dates",
        feedback_axes="cursada,material",
        hostile=False,
        eligible_count=2,
    )

    assert run.metadata == {
        "subject_id": "algebra",
        "user_id": "student-1",
        "origin_visibility": "dm",
        "assistance_mode": "guided_only",
        "outcome": "blocked",
        "crisis_level": "self_harm_ambiguous",
        "agent_id": "a2",
        "routing_kind": "decomposition",
        "specialist_targets": "a2,a3",
        "citation_count": "1",
        "critique_passed": "true",
        "config_fields_read": "dates",
        "feedback_axes": "cursada,material",
        "hostile": "false",
        "eligible_count": "2",
    }
    assert all(isinstance(value, str | int | float | bool) for value in run.metadata.values())


def test_current_message_code_cannot_be_added_to_trace_metadata() -> None:
    parameters = inspect.signature(attach_run_metadata).parameters

    assert "validated_code" not in parameters
    assert "message" not in parameters
    assert "metadata" not in parameters


def test_attach_run_metadata_is_a_noop_without_an_active_langsmith_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(langsmith_observability, "get_current_run_tree", lambda: None)

    attach_run_metadata(outcome=ObservabilityOutcome.OK)


def test_attach_run_metadata_never_changes_behavior_when_langsmith_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise() -> None:
        raise RuntimeError("LangSmith unavailable")

    monkeypatch.setattr(langsmith_observability, "get_current_run_tree", _raise)

    attach_run_metadata(outcome=ObservabilityOutcome.UNAVAILABLE)


def test_publish_metadata_keeps_the_worst_outcome_across_fragments() -> None:
    outcome = _publish_observability_outcome(
        [
            PublishFragmentPolicyBlocked(reason="privacy"),
            PublishFragmentDelivered(),
            PublishFragmentDeliveryFailed(reason="discord_timeout"),
        ]
    )

    assert outcome is ObservabilityOutcome.FAILED


@pytest.mark.parametrize(
    ("dispatch_result", "expected"),
    [
        (OutboundDispatchDelivered(), ObservabilityOutcome.OK),
        (OutboundDispatchUnavailable(), ObservabilityOutcome.UNAVAILABLE),
        (OutboundDispatchFailed(reason="discord_timeout"), ObservabilityOutcome.FAILED),
    ],
)
def test_crisis_metadata_includes_support_dispatch_outcome(
    dispatch_result: OutboundDispatchDelivered
    | OutboundDispatchUnavailable
    | OutboundDispatchFailed,
    expected: ObservabilityOutcome,
) -> None:
    outcome = _crisis_observability_outcome(
        CrisisEscalationCompleted(thread_ref=CrisisThreadRef("thread-1")),
        dispatch_result,
    )

    assert outcome is expected
