"""Behavior tests for OutputPolicy."""

from __future__ import annotations

from discord_bot.domain.models import (
    ActiveEvaluable,
    AssistanceMode,
    ConfigStoreField,
    DiscordSurface,
    OriginVisibility,
    SourceVersion,
    SpecialistReply,
    SubjectId,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.ports.output_policy import (
    BlockedReason,
    OutputPolicyApproved,
    OutputPolicyBlocked,
    OutputPolicyRequest,
    OutputPolicyUnavailable,
)
from discord_bot.infrastructure.output_policy import ConfigStoreOutputPolicy
from tests.fakes.config_store import FakeConfigStore

SUBJECT = SubjectId("algebra")
SOURCE_VERSION = SourceVersion("v1")
PUBLIC_TARGET = PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC)
DM_TARGET = PublishTarget.dm()


def _policy(
    *,
    evaluables: tuple[ActiveEvaluable, ...] = (),
    seed_config: bool = True,
) -> ConfigStoreOutputPolicy:
    store = FakeConfigStore()
    if seed_config:
        store.seed_field(
            subject_id=SUBJECT,
            field=ConfigStoreField.ACTIVE_EVALUABLES,
            value=evaluables,
            source_version=SOURCE_VERSION,
        )
    return ConfigStoreOutputPolicy(store)


def _request(
    *,
    body: str = "Exploremos el ejercicio paso a paso.",
    inbound_message: str = "¿Cómo empiezo este ejercicio?",
    requested_mode: AssistanceMode | None = None,
    origin: OriginVisibility = OriginVisibility.PUBLIC,
    target: PublishTarget = PUBLIC_TARGET,
) -> OutputPolicyRequest:
    return OutputPolicyRequest(
        fragment=SpecialistReply(
            body=body,
            handoff_required=False,
            requested_assistance_mode=requested_mode,
        ),
        inbound_message=inbound_message,
        subject_id=SUBJECT,
        content_origin_visibility=origin,
        publish_target=target,
    )


def test_approves_with_mode_raise_from_requested() -> None:
    policy = _policy(
        evaluables=(
            ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
        ),
    )

    result = policy.evaluate(
        _request(requested_mode=AssistanceMode.REFUSE_SOLUTION),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.REFUSE_SOLUTION)


def test_floor_is_never_lowered_below_active_evaluable() -> None:
    policy = _policy(
        evaluables=(
            ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
        ),
    )

    result = policy.evaluate(_request(requested_mode=AssistanceMode.NORMAL))

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.GUIDED_ONLY)


def test_solution_request_bump_raises_to_refuse_solution() -> None:
    policy = _policy()

    result = policy.evaluate(
        _request(
            body="Exploremos el ejercicio paso a paso.",
            inbound_message="¿Me pasás la solución completa del ejercicio?",
        ),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.REFUSE_SOLUTION)


def test_solution_request_bump_ignores_specialist_draft_body() -> None:
    policy = _policy()

    result = policy.evaluate(
        _request(
            body="¿Me pasás la solución completa del ejercicio?",
            inbound_message="¿Cómo empiezo este ejercicio?",
        ),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.NORMAL)


def test_dm_origin_blocked_on_public_surface() -> None:
    policy = _policy()

    result = policy.evaluate(
        _request(origin=OriginVisibility.DM, target=PUBLIC_TARGET),
    )

    assert result == OutputPolicyBlocked(reason=BlockedReason.PRIVACY)


def test_config_unavailable_fails_closed() -> None:
    policy = _policy(seed_config=False)

    result = policy.evaluate(_request())

    assert result == OutputPolicyUnavailable()


def test_dm_origin_allowed_on_dm_target() -> None:
    policy = _policy()

    result = policy.evaluate(
        _request(origin=OriginVisibility.DM, target=DM_TARGET),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.NORMAL)


def test_public_origin_allowed_on_public_target() -> None:
    policy = _policy()

    result = policy.evaluate(
        _request(origin=OriginVisibility.PUBLIC, target=PUBLIC_TARGET),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.NORMAL)
