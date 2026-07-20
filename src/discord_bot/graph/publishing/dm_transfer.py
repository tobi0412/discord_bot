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
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher, PublishTarget
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.graph.publishing.guarded_publish import (
    GuardedPublishDelivered,
    GuardedPublishPolicyBlocked,
    GuardedPublishResult,
    guarded_publish,
)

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

    def reply_body(self) -> str:
        return TRANSFER_PUBLISHED_REPLY


@dataclass(frozen=True, slots=True)
class DmTransferBlocked:
    """Transfer refused (safety or policy); nothing was published."""

    reason: str

    def reply_body(self) -> str:
        return TRANSFER_BLOCKED_REPLY


@dataclass(frozen=True, slots=True)
class DmTransferEmptyFragment:
    """No fragment text was provided after the explicit command."""

    def reply_body(self) -> str:
        return EMPTY_FRAGMENT_REPLY


@dataclass(frozen=True, slots=True)
class DmTransferUnavailable:
    """Safety, policy, or dispatch could not run; fail closed."""

    def reply_body(self) -> str:
        return TRANSFER_UNAVAILABLE_REPLY


DmTransferResult = (
    DmTransferPublished | DmTransferBlocked | DmTransferEmptyFragment | DmTransferUnavailable
)


def _to_dm_transfer_result(result: GuardedPublishResult) -> DmTransferResult:
    match result:
        case GuardedPublishDelivered():
            return DmTransferPublished()
        case GuardedPublishPolicyBlocked(reason=reason):
            return DmTransferBlocked(reason=reason)
        case _:
            return DmTransferUnavailable()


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
    crisis_level = safety_result.assigned_crisis_level()
    if crisis_level is None:
        return DmTransferUnavailable()
    if crisis_level in _TRANSFER_BLOCK_LEVELS:
        return DmTransferBlocked(reason="crisis")

    traced_body = f"{fragment}\n\n_(compartido desde un DM a pedido de <@{user_id}>)_"
    result = await guarded_publish(
        body=traced_body,
        inbound_message=fragment,
        subject_id=subject_id,
        user_id=user_id,
        content_origin_visibility=OriginVisibility.DM,
        publish_target=PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC),
        output_policy=output_policy,
        outbound_dispatcher=outbound_dispatcher,
        traced_transfer=True,
    )
    return _to_dm_transfer_result(result)


def dm_transfer_reply_body(result: DmTransferResult) -> str:
    """Student-facing DM confirmation for one transfer attempt."""
    return result.reply_body()
