"""Deterministic KB material lookup by source_label (evaluable bridge)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from discord_bot.domain.config_update import ActiveEvaluable
from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.models import AssistanceMode

_CONSIGNA_CUE = re.compile(
    r"(?i)\b(?:consigna|enunciado|tp\s+activo|trabajo\s+pr[aá]ctico(?:\s+activo)?)\b"
)
_VAGUE_TP = re.compile(r"(?i)\b(?:el\s+tp|la\s+consigna|tp\s+activo|evaluable\s+activo)\b")
_SOLUTION_ASK = re.compile(
    r"(?i)\b(?:soluci[oó]n\s+completa|dame\s+la\s+soluci[oó]n|entregable\s+completo)\b"
)
_REFUSE_SOLUTION_ASK = re.compile(r"(?i)\b(?:dame|necesito|quiero).{0,40}\bsoluci")


@dataclass(frozen=True, slots=True)
class MatchedKbMaterials:
    materials: tuple[KbMaterial, ...]
    label: str


@dataclass(frozen=True, slots=True)
class MissingKbMaterial:
    label: str


@dataclass(frozen=True, slots=True)
class AmbiguousEvaluables:
    labels: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SkipAnchoredRetrieval:
    """No consigna-anchored retrieval for this turn."""


AnchoredRetrievalDecision = (
    MatchedKbMaterials | MissingKbMaterial | AmbiguousEvaluables | SkipAnchoredRetrieval
)


def match_kb_materials_by_label(
    *,
    materials: tuple[KbMaterial, ...],
    label: str,
) -> tuple[KbMaterial, ...]:
    """Return materials whose source_label matches ``label`` (case-insensitive)."""

    needle = label.casefold().strip()
    if not needle:
        return ()
    return tuple(
        material
        for material in materials
        if material.source_label is not None and material.source_label.casefold().strip() == needle
    )


def labels_missing_from_kb(
    *,
    materials: tuple[KbMaterial, ...],
    labels: tuple[str, ...],
) -> tuple[str, ...]:
    """Labels with no case-insensitive source_label match in KB (for teacher nudge)."""

    missing: list[str] = []
    for label in labels:
        if not match_kb_materials_by_label(materials=materials, label=label):
            missing.append(label)
    return tuple(missing)


def should_anchor_consigna_retrieval(
    *,
    message: str,
    assistance_mode: AssistanceMode,
) -> bool:
    """D2 + D6: consigna doubt only; never for complete-solution asks / refuse path."""

    if _SOLUTION_ASK.search(message):
        return False
    if assistance_mode is AssistanceMode.REFUSE_SOLUTION and _REFUSE_SOLUTION_ASK.search(message):
        return False
    return _CONSIGNA_CUE.search(message) is not None


def resolve_anchored_retrieval(
    *,
    message: str,
    assistance_mode: AssistanceMode,
    active_evaluables: tuple[ActiveEvaluable, ...],
    materials: tuple[KbMaterial, ...],
) -> AnchoredRetrievalDecision:
    """Decide preload / fail / disambiguate for an active-evaluable consigna turn."""

    label_decision = resolve_anchored_label(
        message=message,
        assistance_mode=assistance_mode,
        active_evaluables=active_evaluables,
    )
    if isinstance(label_decision, (SkipAnchoredRetrieval, AmbiguousEvaluables)):
        return label_decision

    matched = match_kb_materials_by_label(materials=materials, label=label_decision)
    if not matched:
        return MissingKbMaterial(label=label_decision)
    return MatchedKbMaterials(materials=matched, label=label_decision)


def resolve_anchored_label(
    *,
    message: str,
    assistance_mode: AssistanceMode,
    active_evaluables: tuple[ActiveEvaluable, ...],
) -> str | AmbiguousEvaluables | SkipAnchoredRetrieval:
    """Resolve which evaluable label to anchor, without listing KB materials."""

    if not should_anchor_consigna_retrieval(
        message=message,
        assistance_mode=assistance_mode,
    ):
        return SkipAnchoredRetrieval()
    if not active_evaluables:
        return SkipAnchoredRetrieval()

    labels = _resolve_labels(message=message, active_evaluables=active_evaluables)
    if labels is None:
        return SkipAnchoredRetrieval()
    if isinstance(labels, AmbiguousEvaluables):
        return labels
    return labels[0]


def missing_consigna_body(label: str) -> str:
    return (
        f'No encontré la consigna publicada en la base de conocimiento con el nombre "{label}". '
        "Pedile a tu docente que la incorpore con /incorporar-material usando exactamente "
        "ese nombre; hasta entonces no puedo orientarte desde apuntes de clase genéricos."
    )


def ambiguous_evaluables_body(labels: tuple[str, ...]) -> str:
    options = " o ".join(f'"{label}"' for label in labels)
    return (
        "Hay más de un evaluable activo. ¿Te referís a "
        f"{options}? Nombrá cuál y te ayudo con esa consigna."
    )


def _resolve_labels(
    *,
    message: str,
    active_evaluables: tuple[ActiveEvaluable, ...],
) -> tuple[str, ...] | AmbiguousEvaluables | None:
    named = tuple(item.label for item in active_evaluables if _label_mentioned(message, item.label))
    if len(named) == 1:
        return named
    if len(named) > 1:
        return AmbiguousEvaluables(labels=named)
    if len(active_evaluables) == 1:
        return (active_evaluables[0].label,)
    if _VAGUE_TP.search(message) or _CONSIGNA_CUE.search(message):
        return AmbiguousEvaluables(labels=tuple(item.label for item in active_evaluables))
    return None


def _label_mentioned(message: str, label: str) -> bool:
    """True when ``label`` appears as a whole phrase (not a prefix of another word)."""

    pattern = re.compile(rf"(?i)(?<!\w){re.escape(label.strip())}(?!\w)")
    return pattern.search(message) is not None
