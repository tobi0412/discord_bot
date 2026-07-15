"""A3 administrative orientation agent."""

from __future__ import annotations

import json
import re
from enum import StrEnum

from discord_bot.domain.models import (
    ActiveEvaluable,
    AssistanceMode,
    ConfigStoreField,
    ConfigStoreFieldAvailable,
    ConfigStoreFieldValue,
    SpecialistReply,
    SubjectId,
)
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionUnavailable,
)


def _compile_patterns(*patterns: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns)


_DATES_PATTERNS = _compile_patterns(
    r"\bfecha\b",
    r"\bcu[aá]ndo\b",
    r"\bparcial\b",
    r"\bexamen\b",
)

_MODALITY_PATTERNS = _compile_patterns(
    r"\bmodalidad\b",
    r"\bpresencial\b",
    r"\bvirtual\b",
    r"\bcurs[ao]\b",
)

_RULES_PATTERNS = _compile_patterns(
    r"\bregla\b",
    r"\bcondici[oó]n\b",
    r"\bevaluaci[oó]n\b",
    r"\baprobaci[oó]n\b",
    r"\basistencia\b",
)

_ACTIVE_EVALUABLES_PATTERNS = _compile_patterns(
    r"\btp activo\b",
    r"\btrabajo pr[aá]ctico activo\b",
    r"\bevaluable activo\b",
    r"\bentrega activa\b",
)

_PERSONAL_CASE_PATTERNS = _compile_patterns(
    r"\bcertificado\b",
    r"\bexcepci[oó]n\b",
    r"\binscripci[oó]n\b",
    r"\btr[aá]mite\b",
    r"\bjustific(?:ar|aci[oó]n|o|an)?\s+(?:la\s+)?(?:falta|inasistencia)\b",
    r"\bme (?:corresponde|justifican|anotan|inscriben)\b",
)

_FIELD_PATTERNS: tuple[tuple[ConfigStoreField, tuple[re.Pattern[str], ...]], ...] = (
    (ConfigStoreField.DATES, _DATES_PATTERNS),
    (ConfigStoreField.MODALITY, _MODALITY_PATTERNS),
    (ConfigStoreField.RULES, _RULES_PATTERNS),
    (ConfigStoreField.ACTIVE_EVALUABLES, _ACTIVE_EVALUABLES_PATTERNS),
)

_FIELD_BY_CATEGORY: dict[str, ConfigStoreField] = {
    "dates": ConfigStoreField.DATES,
    "rules": ConfigStoreField.RULES,
    "modality": ConfigStoreField.MODALITY,
    "active_evaluables": ConfigStoreField.ACTIVE_EVALUABLES,
}

_A3_CLASSIFICATION_SYSTEM = (
    "Classify the administrative student message. "
    "Reply with JSON only using one category: personal_admin_case, dates, rules, "
    "modality, active_evaluables, out_of_scope, unknown. Do not answer the question."
)


class _AdminCategory(StrEnum):
    PERSONAL_ADMIN_CASE = "personal_admin_case"
    OUT_OF_SCOPE = "out_of_scope"
    UNKNOWN = "unknown"


_AdminClassification = ConfigStoreField | _AdminCategory


class A3AdminAgent:
    """Reactive administrative orientation from Config Store."""

    def __init__(
        self,
        *,
        config_store: ConfigStore,
        llm_client: LLMClient,
        human_referral: str,
    ) -> None:
        self._config_store = config_store
        self._llm_client = llm_client
        self._human_referral = human_referral

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
    ) -> SpecialistReply:
        if _is_personal_admin_case(message):
            return SpecialistReply(
                body=_personal_case_reply(human_referral=self._human_referral),
                handoff_required=False,
            )

        classification = await self._classify(message)
        if isinstance(classification, _AdminCategory):
            if classification is _AdminCategory.PERSONAL_ADMIN_CASE:
                return SpecialistReply(
                    body=_personal_case_reply(human_referral=self._human_referral),
                    handoff_required=False,
                )
            if classification is _AdminCategory.UNKNOWN:
                return SpecialistReply(
                    body=_unavailable_reply(human_referral=self._human_referral),
                    handoff_required=False,
                )
            return SpecialistReply(body="", handoff_required=True)

        field = classification
        result = await self._config_store.get_field(subject_id=subject_id, field=field)
        if isinstance(result, ConfigStoreFieldAvailable):
            return SpecialistReply(
                body=_available_reply(
                    field=field,
                    value=_format_config_value(field=field, value=result.value),
                    source_version=str(result.source_version),
                ),
                handoff_required=False,
            )
        return SpecialistReply(
            body=_unavailable_reply(human_referral=self._human_referral),
            handoff_required=False,
        )

    async def _classify(self, message: str) -> _AdminClassification:
        field = _classify_by_rules(message)
        if field is not None:
            return field

        result = await self._llm_client.complete(
            LlmCompletionRequest(
                prompt=message,
                system=_A3_CLASSIFICATION_SYSTEM,
                logical_caller="a3.admin_classification",
            )
        )
        if isinstance(result, LlmCompletionUnavailable):
            return _AdminCategory.UNKNOWN
        return _classification_from_llm_content(result.content)


def _classify_by_rules(message: str) -> ConfigStoreField | None:
    for field, patterns in _FIELD_PATTERNS:
        if any(pattern.search(message) for pattern in patterns):
            return field
    return None


def _classification_from_llm_content(content: str) -> _AdminClassification:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return _AdminCategory.UNKNOWN

    category = payload.get("category")
    if not isinstance(category, str):
        return _AdminCategory.UNKNOWN
    if category in _FIELD_BY_CATEGORY:
        return _FIELD_BY_CATEGORY[category]
    if category == _AdminCategory.PERSONAL_ADMIN_CASE.value:
        return _AdminCategory.PERSONAL_ADMIN_CASE
    if category == _AdminCategory.OUT_OF_SCOPE.value:
        return _AdminCategory.OUT_OF_SCOPE
    return _AdminCategory.UNKNOWN


def _is_personal_admin_case(message: str) -> bool:
    return any(pattern.search(message) for pattern in _PERSONAL_CASE_PATTERNS)


def _available_reply(*, field: ConfigStoreField, value: str, source_version: str) -> str:
    return (
        "Información publicada para la cursada:\n"
        f"{value}\n\n"
        f"Fuente: Config Store / {field.value} / versión {source_version}"
    )


def _format_config_value(*, field: ConfigStoreField, value: ConfigStoreFieldValue) -> str:
    if field is ConfigStoreField.ACTIVE_EVALUABLES:
        evaluables = _active_evaluables(value)
        if not evaluables:
            return "No hay evaluables activos publicados."
        labels = ", ".join(evaluable.label for evaluable in evaluables)
        return f"Evaluables activos: {labels}."
    return str(value)


def _active_evaluables(value: ConfigStoreFieldValue) -> tuple[ActiveEvaluable, ...]:
    if isinstance(value, tuple) and all(isinstance(item, ActiveEvaluable) for item in value):
        return value
    return ()


def _unavailable_reply(*, human_referral: str) -> str:
    return f"No tengo esa información administrativa publicada disponible.\n{human_referral}"


def _personal_case_reply(*, human_referral: str) -> str:
    return (
        "No puedo decidir casos administrativos personales ni validar elegibilidad individual.\n"
        f"{human_referral}"
    )
