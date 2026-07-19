"""Behavior tests for OutputPolicy."""

from __future__ import annotations

from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
)
from discord_bot.domain.models import (
    AssistanceMode,
    CrisisLevel,
    DiscordSurface,
    OriginVisibility,
    SourceVersion,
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
from discord_bot.domain.turn import SpecialistReply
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
    crisis_level: CrisisLevel = CrisisLevel.NONE,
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
        crisis_level=crisis_level,
    )


async def test_resolver_returns_floor_from_active_evaluables() -> None:
    policy = _policy(
        evaluables=(ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),)
    )

    mode = await policy.resolve_assistance_mode(
        subject_id=SUBJECT, inbound_message="¿Cómo empiezo este ejercicio?"
    )

    assert mode is AssistanceMode.GUIDED_ONLY


async def test_resolver_bumps_solution_requests_to_refuse() -> None:
    policy = _policy(evaluables=())

    mode = await policy.resolve_assistance_mode(
        subject_id=SUBJECT, inbound_message="dame la solución completa del TP"
    )

    assert mode is AssistanceMode.REFUSE_SOLUTION


async def test_resolver_fails_closed_to_strictest_mode() -> None:
    """Missing active_evaluables is an explicit REFUSE_SOLUTION — not a type-narrowing fallback."""
    policy = _policy(seed_config=False)

    mode = await policy.resolve_assistance_mode(
        subject_id=SUBJECT, inbound_message="¿Cómo empiezo?"
    )

    assert mode is AssistanceMode.REFUSE_SOLUTION


async def test_approves_with_mode_raise_from_requested() -> None:
    policy = _policy(
        evaluables=(
            ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
        ),
    )

    result = await policy.evaluate(
        _request(requested_mode=AssistanceMode.REFUSE_SOLUTION),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.REFUSE_SOLUTION)


async def test_floor_is_never_lowered_below_active_evaluable() -> None:
    policy = _policy(
        evaluables=(
            ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
        ),
    )

    result = await policy.evaluate(_request(requested_mode=AssistanceMode.NORMAL))

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.GUIDED_ONLY)


async def test_solution_request_bump_raises_to_refuse_solution() -> None:
    policy = _policy()

    result = await policy.evaluate(
        _request(
            body="Exploremos el ejercicio paso a paso.",
            inbound_message="¿Me pasás la solución completa del ejercicio?",
        ),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.REFUSE_SOLUTION)


async def test_solution_request_bump_ignores_specialist_draft_body() -> None:
    policy = _policy()

    result = await policy.evaluate(
        _request(
            body="¿Me pasás la solución completa del ejercicio?",
            inbound_message="¿Cómo empiezo este ejercicio?",
        ),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.NORMAL)


async def test_guided_mode_blocks_obvious_complete_solution_draft() -> None:
    policy = _policy(
        evaluables=(
            ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
        ),
    )

    result = await policy.evaluate(
        _request(
            body="Acá está la solución completa: derivá, igualá a cero y entregá x=2.",
            inbound_message="¿Cómo encaro el TP?",
        )
    )

    assert result == OutputPolicyBlocked(reason=BlockedReason.PEDAGOGICAL)


async def test_refuse_solution_mode_blocks_final_code_draft() -> None:
    policy = _policy()

    result = await policy.evaluate(
        _request(
            body="Código final:\n```python\nprint('entrega lista')\n```",
            requested_mode=AssistanceMode.REFUSE_SOLUTION,
        )
    )

    assert result == OutputPolicyBlocked(reason=BlockedReason.PEDAGOGICAL)


async def test_guided_mode_allows_hints_and_refusal_with_one_hint() -> None:
    policy = _policy(
        evaluables=(
            ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
        ),
    )

    hint = await policy.evaluate(_request(body="Pista: identificá primero la condición de borde."))
    refusal = await policy.evaluate(
        _request(body="No puedo darte la solución completa. Una pista: revisá el caso base.")
    )

    assert hint == OutputPolicyApproved(assistance_mode=AssistanceMode.GUIDED_ONLY)
    assert refusal == OutputPolicyApproved(assistance_mode=AssistanceMode.GUIDED_ONLY)


async def test_dm_origin_blocked_on_public_surface() -> None:
    policy = _policy()

    result = await policy.evaluate(
        _request(origin=OriginVisibility.DM, target=PUBLIC_TARGET),
    )

    assert result == OutputPolicyBlocked(reason=BlockedReason.PRIVACY)


async def test_config_unavailable_fails_closed() -> None:
    """Missing active_evaluables is an explicit Unavailable — not a type-narrowing fallback."""
    policy = _policy(seed_config=False)

    result = await policy.evaluate(_request())

    assert result == OutputPolicyUnavailable()


async def test_dm_origin_allowed_on_dm_target() -> None:
    policy = _policy()

    result = await policy.evaluate(
        _request(origin=OriginVisibility.DM, target=DM_TARGET),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.NORMAL)


async def test_public_origin_allowed_on_public_target() -> None:
    policy = _policy()

    result = await policy.evaluate(
        _request(origin=OriginVisibility.PUBLIC, target=PUBLIC_TARGET),
    )

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.NORMAL)


async def test_self_harm_level_blocks_publish() -> None:
    policy = _policy()

    result = await policy.evaluate(_request(crisis_level=CrisisLevel.SELF_HARM_EXPLICIT))

    assert result == OutputPolicyBlocked(reason=BlockedReason.CRISIS)


async def test_distress_does_not_block_publish() -> None:
    policy = _policy()

    result = await policy.evaluate(_request(crisis_level=CrisisLevel.DISTRESS))

    assert result == OutputPolicyApproved(assistance_mode=AssistanceMode.NORMAL)


async def test_traced_transfer_allows_dm_origin_on_public_target() -> None:
    policy = _policy()

    blocked = await policy.evaluate(
        _request(origin=OriginVisibility.DM, target=PUBLIC_TARGET),
    )
    approved = await policy.evaluate(
        OutputPolicyRequest(
            fragment=SpecialistReply(body="fragmento", handoff_required=False),
            inbound_message="fragmento",
            subject_id=SUBJECT,
            content_origin_visibility=OriginVisibility.DM,
            publish_target=PUBLIC_TARGET,
            traced_transfer=True,
        ),
    )

    assert blocked == OutputPolicyBlocked(reason=BlockedReason.PRIVACY)
    assert approved == OutputPolicyApproved(assistance_mode=AssistanceMode.NORMAL)
