"""Node callables and deterministic rendering for A3."""

from __future__ import annotations

import re
from typing import Any, cast

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.messages.tool import ToolCall
from langgraph.runtime import Runtime

from discord_bot.domain.config_update import (
    ActiveEvaluable,
    AdminDeferReason,
    ConfigStoreField,
    ConfigStoreFieldValue,
)
from discord_bot.domain.turn import SpecialistReply
from discord_bot.graph.agents.a3_admin.prompts import A3_HUMAN_REFERRAL
from discord_bot.graph.agents.a3_admin.state import (
    A3Context,
    A3State,
    ConfigFieldLookup,
)
from discord_bot.graph.agents.a3_admin.tools import (
    A3_TOOLS,
    DeferAdminArguments,
    GetConfigFieldArguments,
)
from discord_bot.graph.tool_calling import invoke_tool_model

MAX_CONFIG_FIELD_READS = len(ConfigStoreField)


def _compile_patterns(*patterns: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns)


_PERSONAL_CASE_PATTERNS = _compile_patterns(
    r"\bcertificado\b",
    r"\bexcepci[oó]n\b",
    r"\binscripci[oó]n\b",
    r"\btr[aá]mite\b",
    r"\bjustific(?:ar|aci[oó]n|o|an)?\s+(?:la\s+)?(?:falta|inasistencia)\b",
    r"\bme (?:corresponde|justifican|anotan|inscriben)\b",
)

# Specific date sub-topics: when the student names one, the published dates text must
# mention it too — otherwise we fail closed instead of dumping unrelated dates.
_DATE_TOPIC_RULES: tuple[tuple[re.Pattern[str], re.Pattern[str]], ...] = (
    (
        re.compile(r"\brecuperator|\brecuperaci[oó]n\b", re.IGNORECASE),
        re.compile(r"\brecuperator|\brecuperaci[oó]n\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\bfinal\b", re.IGNORECASE),
        re.compile(r"\bfinal\b", re.IGNORECASE),
    ),
    (
        re.compile(
            r"\bentrega\b|\btrabajo\s+pr[aá]ctico\b|\btp\d*\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\bentrega\b|\btrabajo\s+pr[aá]ctico\b|\btp\d*\b",
            re.IGNORECASE,
        ),
    ),
    (
        re.compile(r"\bparcial\b|\bexamen\b", re.IGNORECASE),
        re.compile(r"\bparcial\b|\bexamen\b", re.IGNORECASE),
    ),
)


async def model_node(state: A3State, runtime: Runtime[A3Context]) -> dict[str, Any]:
    """Take one bounded model turn, unless the deterministic personal-case rule applies."""
    model_calls = state.get("model_calls", 0)
    if model_calls == 0 and _is_personal_admin_case(_latest_human_message(state)):
        return {"defer_reason": AdminDeferReason.PERSONAL_ADMIN_CASE}

    response = await invoke_tool_model(
        model=runtime.context.chat_model,
        tools=A3_TOOLS,
        tool_choice="required" if model_calls == 0 else "auto",
        messages=state["messages"],
    )
    if response is None:
        return {"model_calls": model_calls + 1, "messages": [AIMessage(content="")]}
    selected = _bounded_valid_calls(
        response.tool_calls,
        remaining_reads=MAX_CONFIG_FIELD_READS - state.get("read_count", 0),
        already_read_fields={lookup.field for lookup in state.get("lookups", ())},
    )
    return {
        "model_calls": model_calls + 1,
        "messages": [AIMessage(content=response.content, tool_calls=selected)],
    }


def route_after_model(state: A3State) -> str:
    """Execute selected tools or render the deterministic reply."""
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else "render"


def collect_tool_results(state: A3State) -> dict[str, Any]:
    """Collect ToolNode artifacts into typed A3 state."""
    tool_messages: list[ToolMessage] = []
    for message in reversed(state["messages"]):
        if isinstance(message, AIMessage):
            break
        if isinstance(message, ToolMessage):
            tool_messages.append(message)
    tool_messages.reverse()

    lookups = list(state.get("lookups", ()))
    defer_reason = state.get("defer_reason")
    for message in tool_messages:
        artifact = message.artifact
        if isinstance(artifact, ConfigFieldLookup):
            lookups.append(artifact)
        elif isinstance(artifact, AdminDeferReason):
            defer_reason = artifact
    return {
        "lookups": tuple(lookups),
        "read_count": len(lookups),
        "defer_reason": defer_reason,
    }


def route_after_tools(state: A3State) -> str:
    """Continue the bounded read loop or render its collected provenance."""
    if state.get("defer_reason") is not None:
        return "render"
    if state.get("read_count", 0) >= MAX_CONFIG_FIELD_READS:
        return "render"
    return "model"


def render_node(state: A3State, runtime: Runtime[A3Context]) -> dict[str, SpecialistReply]:
    """Render a reply only from deterministic state and Config Store artifacts."""
    defer_reason = state.get("defer_reason")
    if defer_reason is AdminDeferReason.PERSONAL_ADMIN_CASE:
        reply = SpecialistReply(
            body=_personal_case_reply(),
            handoff_required=False,
        )
    elif defer_reason is AdminDeferReason.OUT_OF_SCOPE:
        reply = SpecialistReply(body="", handoff_required=True)
    elif not state.get("lookups"):
        reply = SpecialistReply(
            body=_unavailable_reply(),
            handoff_required=False,
        )
    else:
        reply = SpecialistReply(
            body=_config_reply(
                question=_latest_human_message(state),
                lookups=state["lookups"],
            ),
            handoff_required=False,
        )
    return {"reply": reply}


def _bounded_valid_calls(
    calls: list[ToolCall],
    *,
    remaining_reads: int,
    already_read_fields: set[ConfigStoreField],
) -> list[ToolCall]:
    selected: list[ToolCall] = []
    selected_fields = set(already_read_fields)
    reads_left = remaining_reads
    for call in calls:
        if call["name"] == "get_config_field":
            if reads_left <= 0:
                continue
            try:
                arguments = GetConfigFieldArguments.model_validate(call["args"])
            except ValueError:
                continue
            if arguments.field in selected_fields:
                continue
            selected.append(call)
            selected_fields.add(arguments.field)
            reads_left -= 1
        elif call["name"] == "defer_admin":
            try:
                DeferAdminArguments.model_validate(call["args"])
            except ValueError:
                continue
            selected.append(call)
    return selected


def _latest_human_message(state: A3State) -> str:
    for message in reversed(state["messages"]):
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            return message.content
    return ""


def _is_personal_admin_case(message: str) -> bool:
    return any(pattern.search(message) for pattern in _PERSONAL_CASE_PATTERNS)


def _config_reply(
    *,
    question: str,
    lookups: tuple[ConfigFieldLookup, ...],
) -> str:
    if len(lookups) == 1:
        lookup = lookups[0]
        published = lookup.result.published()
        if published is not None:
            value, source_version = published
            if not _published_value_covers_question(
                field=lookup.field,
                question=question,
                value=value,
            ):
                return _unavailable_reply()
            return _available_reply(
                field=lookup.field,
                value=_format_config_value(field=lookup.field, value=value),
                source_version=str(source_version),
            )
        return _unavailable_reply()

    sections: list[str] = []
    has_unavailable = False
    for lookup in lookups:
        published = lookup.result.published()
        if published is not None:
            value, source_version = published
            if not _published_value_covers_question(
                field=lookup.field,
                question=question,
                value=value,
            ):
                has_unavailable = True
                sections.append(f"{lookup.field.value}: información publicada no disponible.")
            else:
                sections.append(
                    f"{_format_config_value(field=lookup.field, value=value)}\n"
                    f"Fuente: Config Store / {lookup.field.value} / "
                    f"versión {source_version}"
                )
        else:
            has_unavailable = True
            sections.append(f"{lookup.field.value}: información publicada no disponible.")
    body = "Información publicada para la cursada:\n" + "\n\n".join(sections)
    if has_unavailable:
        body += f"\n\n{A3_HUMAN_REFERRAL}"
    return body


def _published_value_covers_question(
    *,
    field: ConfigStoreField,
    question: str,
    value: ConfigStoreFieldValue,
) -> bool:
    if field is ConfigStoreField.DATES:
        return _dates_value_covers_question(question=question, value=str(value))
    return True


def _dates_value_covers_question(*, question: str, value: str) -> bool:
    for question_pattern, value_pattern in _DATE_TOPIC_RULES:
        if question_pattern.search(question):
            return bool(value_pattern.search(value))
    return True


def _available_reply(*, field: ConfigStoreField, value: str, source_version: str) -> str:
    return (
        "Información publicada para la cursada:\n"
        f"{value}\n\n"
        f"Fuente: Config Store / {field.value} / versión {source_version}"
    )


def _format_config_value(*, field: ConfigStoreField, value: ConfigStoreFieldValue) -> str:
    if field is ConfigStoreField.ACTIVE_EVALUABLES:
        evaluables = cast(tuple[ActiveEvaluable, ...], value)
        if not evaluables:
            return "No hay evaluables activos publicados."
        labels = ", ".join(evaluable.label for evaluable in evaluables)
        return f"Evaluables activos: {labels}."
    return str(value)


def _unavailable_reply() -> str:
    return f"No tengo esa información administrativa publicada disponible.\n{A3_HUMAN_REFERRAL}"


def _personal_case_reply() -> str:
    return (
        "No puedo decidir casos administrativos personales ni validar elegibilidad individual.\n"
        f"{A3_HUMAN_REFERRAL}"
    )
