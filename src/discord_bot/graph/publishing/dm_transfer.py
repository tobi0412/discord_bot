"""Traced DM-to-public transfer of one student-quoted fragment."""

from __future__ import annotations

from dataclasses import dataclass

from discord_bot.domain.models import (
    CrisisLevel,
    DiscordSurface,
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.output_policy import (
    OutputPolicy,
    OutputPolicyApproved,
    OutputPolicyBlocked,
    OutputPolicyRequest,
)
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassificationUnavailable,
    SafetyClassifier,
)
from discord_bot.domain.turn import SpecialistReply

_TRANSFER_BLOCK_LEVELS: frozenset[CrisisLevel] = frozenset(
    {
        CrisisLevel.SELF_HARM_AMBIGUOUS,
        CrisisLevel.SELF_HARM_EXPLICIT,
        CrisisLevel.IMMINENT_RISK,
    }
)

EMPTY_FRAGMENT_REPLY = (
    "Para compartir algo en el canal escribí `publicar:` seguido del fragmento "
    "exacto que querés hacer público."
)
TRANSFER_PUBLISHED_REPLY = (
    "Listo: publiqué tu fragmento en el canal de la materia, con la aclaración "
    "de que lo compartiste desde este DM."
)
TRANSFER_BLOCKED_REPLY = (
    "No puedo publicar ese fragmento en el canal. Si necesitás ayuda, seguimos por acá."
)
TRANSFER_UNAVAILABLE_REPLY = (
    "No pude publicar el fragmento en este momento; nada fue compartido. "
    "Volvé a intentarlo más tarde."
)


@dataclass(frozen=True, slots=True)
class DmTransferPublished:
    """Fragment was published to the subject's public channel with a trace."""


@dataclass(frozen=True, slots=True)
class DmTransferBlocked:
    """Transfer refused (safety or policy); nothing was published."""

    reason: str


@dataclass(frozen=True, slots=True)
class DmTransferEmptyFragment:
    """No fragment text was provided after the explicit command."""


@dataclass(frozen=True, slots=True)
class DmTransferUnavailable:
    """Safety, policy, or dispatch could not run; fail closed."""


DmTransferResult = (
    DmTransferPublished | DmTransferBlocked | DmTransferEmptyFragment | DmTransferUnavailable
)


async def transfer_dm_fragment(
    *,
    fragment_text: str,
    subject_id: SubjectId,
    user_id: UserId,
    safety_classifier: SafetyClassifier,
    output_policy: OutputPolicy,
    outbound_dispatcher: OutboundDispatcher,
) -> DmTransferResult:
    """Publish one explicitly student-quoted DM fragment with a visible trace."""
    fragment = fragment_text.strip()
    if not fragment:
        return DmTransferEmptyFragment()

    safety_result = await safety_classifier.classify(message=fragment)
    if isinstance(safety_result, SafetyClassificationUnavailable):
        return DmTransferUnavailable()
    if safety_result.crisis_level in _TRANSFER_BLOCK_LEVELS:
        return DmTransferBlocked(reason="crisis")

    traced_body = f"{fragment}\n\n_(compartido desde un DM a pedido de <@{user_id}>)_"
    policy_result = await output_policy.evaluate(
        OutputPolicyRequest(
            fragment=SpecialistReply(body=traced_body, handoff_required=False),
            inbound_message=fragment,
            subject_id=subject_id,
            content_origin_visibility=OriginVisibility.DM,
            publish_target=PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC),
            traced_transfer=True,
        )
    )
    if isinstance(policy_result, OutputPolicyBlocked):
        return DmTransferBlocked(reason=policy_result.reason.value)
    if not isinstance(policy_result, OutputPolicyApproved):
        return DmTransferUnavailable()

    dispatch = await outbound_dispatcher.dispatch(
        OutboundDispatchRequest(
            body=traced_body,
            assistance_mode=policy_result.assistance_mode,
            publish_target=PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC),
            subject_id=subject_id,
            user_id=user_id,
        )
    )
    if isinstance(dispatch, OutboundDispatchDelivered):
        return DmTransferPublished()
    return DmTransferUnavailable()


def dm_transfer_reply_body(result: DmTransferResult) -> str:
    """Student-facing DM confirmation for one transfer attempt."""
    if isinstance(result, DmTransferPublished):
        return TRANSFER_PUBLISHED_REPLY
    if isinstance(result, DmTransferEmptyFragment):
        return EMPTY_FRAGMENT_REPLY
    if isinstance(result, DmTransferBlocked):
        return TRANSFER_BLOCKED_REPLY
    return TRANSFER_UNAVAILABLE_REPLY
