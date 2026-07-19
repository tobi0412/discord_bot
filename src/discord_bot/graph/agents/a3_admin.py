"""A3 administrative orientation as a bounded native-tool subgraph."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.messages.tool import ToolCall
from langchain_core.tools import InjectedToolArg, tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, ToolRuntime
from langgraph.runtime import Runtime
from pydantic import BaseModel, SkipValidation

from discord_bot.domain.config_update import (
    ActiveEvaluable,
    AdminDeferReason,
    ConfigStoreField,
    ConfigStoreFieldAvailable,
    ConfigStoreFieldResult,
    ConfigStoreFieldValue,
)
from discord_bot.domain.models import (
    AssistanceMode,
    SubjectId,
)
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.turn import (
    SpecialistReply,
    ValidatedCode,
)
from discord_bot.graph.tool_calling import invoke_tool_model

MAX_CONFIG_FIELD_READS = len(ConfigStoreField)
A3_RECURSION_LIMIT = MAX_CONFIG_FIELD_READS * 3 + 4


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

_A3_SYSTEM = (
    "Orientá consultas administrativas usando solamente las herramientas. "
    "Para información general publicada, llamá get_config_field una vez por cada "
    "campo necesario: dates, rules, modality o active_evaluables. "
    "Usá defer_admin para casos personales, pedidos fuera del dominio administrativo "
    "o consultas que no puedas mapear con seguridad. No inventes ni redactes la respuesta: "
    "la aplicación la construye de forma determinística desde Config Store."
)


class GetConfigFieldArguments(BaseModel):
    """Arguments for one bounded Config Store read."""

    field: ConfigStoreField


class DeferAdminArguments(BaseModel):
    """Explicit A3 abstention or handoff."""

    reason: AdminDeferReason


@dataclass(frozen=True, slots=True)
class ConfigFieldLookup:
    """One executed Config Store read and its typed result."""

    field: ConfigStoreField
    result: ConfigStoreFieldResult


@dataclass(frozen=True, slots=True)
class A3Context:
    """Run-scoped dependencies and isolation key; never model arguments."""

    subject_id: SubjectId
    config_store: Annotated[ConfigStore, SkipValidation]
    chat_model: Annotated[BaseChatModel, SkipValidation]
    human_referral: str


class A3State(TypedDict, total=False):
    """Messages plus bounded read-loop state."""

    messages: Annotated[list[AnyMessage], add_messages]
    model_calls: int
    read_count: int
    lookups: tuple[ConfigFieldLookup, ...]
    defer_reason: AdminDeferReason | None
    reply: SpecialistReply


@tool(response_format="content_and_artifact")
async def get_config_field(
    field: ConfigStoreField,
    runtime: Annotated[ToolRuntime[A3Context, A3State], InjectedToolArg],
) -> tuple[str, ConfigFieldLookup]:
    """Read one published administrative field from Config Store."""
    context = runtime.context
    result = await context.config_store.get_field(
        subject_id=context.subject_id,
        field=field,
    )
    if isinstance(result, ConfigStoreFieldAvailable):
        content = f"{field.value} is available from source version {result.source_version}."
    else:
        content = f"{field.value} is not published."
    return content, ConfigFieldLookup(field=field, result=result)


@tool(response_format="content_and_artifact")
def defer_admin(reason: AdminDeferReason) -> tuple[str, AdminDeferReason]:
    """Abstain or hand off without answering administratively."""
    return f"Administrative handling deferred: {reason.value}.", reason


_A3_TOOLS = (get_config_field, defer_admin)


async def _model_node(state: A3State, runtime: Runtime[A3Context]) -> dict[str, Any]:
    model_calls = state.get("model_calls", 0)
    response = await invoke_tool_model(
        model=runtime.context.chat_model,
        tools=_A3_TOOLS,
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


def _route_after_model(state: A3State) -> str:
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else "render"


def _collect_tool_results(state: A3State) -> dict[str, Any]:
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


def _route_after_tools(state: A3State) -> str:
    if state.get("defer_reason") is not None:
        return "render"
    if state.get("read_count", 0) >= MAX_CONFIG_FIELD_READS:
        return "render"
    return "model"


def _render_node(state: A3State, runtime: Runtime[A3Context]) -> dict[str, SpecialistReply]:
    defer_reason = state.get("defer_reason")
    if defer_reason is AdminDeferReason.PERSONAL_ADMIN_CASE:
        reply = SpecialistReply(
            body=_personal_case_reply(human_referral=runtime.context.human_referral),
            handoff_required=False,
        )
    elif defer_reason is AdminDeferReason.OUT_OF_SCOPE:
        reply = SpecialistReply(body="", handoff_required=True)
    elif not state.get("lookups"):
        reply = SpecialistReply(
            body=_unavailable_reply(human_referral=runtime.context.human_referral),
            handoff_required=False,
        )
    else:
        reply = SpecialistReply(
            body=_config_reply(
                lookups=state["lookups"],
                human_referral=runtime.context.human_referral,
            ),
            handoff_required=False,
        )
    return {"reply": reply}


def build_a3_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[A3State, A3Context, A3State, A3State]:
    """Compile the explicit model → ToolNode → collect bounded read loop."""
    graph: StateGraph[A3State, A3Context, A3State, A3State] = StateGraph(
        A3State,
        context_schema=A3Context,
    )
    graph.add_node("model", _model_node)
    graph.add_node("tools", ToolNode(_A3_TOOLS, handle_tool_errors=False))
    graph.add_node("collect", _collect_tool_results)
    graph.add_node("render", _render_node)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", _route_after_model, ["tools", "render"])
    graph.add_edge("tools", "collect")
    graph.add_conditional_edges("collect", _route_after_tools, ["model", "render"])
    graph.add_edge("render", END)
    return graph.compile(checkpointer=checkpointer)


class A3AdminAgent:
    """Reactive administrative orientation from Config Store."""

    def __init__(
        self,
        *,
        config_store: ConfigStore,
        chat_model: BaseChatModel,
        human_referral: str,
    ) -> None:
        self._config_store = config_store
        self._chat_model = chat_model
        self._human_referral = human_referral
        self._graph = build_a3_graph()

    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
        validated_code: ValidatedCode | None = None,
    ) -> SpecialistReply:
        del assistance_mode, validated_code
        if _is_personal_admin_case(message):
            return SpecialistReply(
                body=_personal_case_reply(human_referral=self._human_referral),
                handoff_required=False,
            )
        result = await self._graph.ainvoke(
            {
                "messages": [
                    SystemMessage(content=_A3_SYSTEM),
                    HumanMessage(content=message),
                ],
                "model_calls": 0,
                "read_count": 0,
                "lookups": (),
                "defer_reason": None,
            },
            context=A3Context(
                subject_id=subject_id,
                config_store=self._config_store,
                chat_model=self._chat_model,
                human_referral=self._human_referral,
            ),
            config={"recursion_limit": A3_RECURSION_LIMIT},
        )
        return cast(SpecialistReply, result["reply"])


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


def _is_personal_admin_case(message: str) -> bool:
    return any(pattern.search(message) for pattern in _PERSONAL_CASE_PATTERNS)


def _config_reply(
    *,
    lookups: tuple[ConfigFieldLookup, ...],
    human_referral: str,
) -> str:
    if len(lookups) == 1:
        lookup = lookups[0]
        if isinstance(lookup.result, ConfigStoreFieldAvailable):
            return _available_reply(
                field=lookup.field,
                value=_format_config_value(field=lookup.field, value=lookup.result.value),
                source_version=str(lookup.result.source_version),
            )
        return _unavailable_reply(human_referral=human_referral)

    sections: list[str] = []
    has_unavailable = False
    for lookup in lookups:
        if isinstance(lookup.result, ConfigStoreFieldAvailable):
            sections.append(
                f"{_format_config_value(field=lookup.field, value=lookup.result.value)}\n"
                f"Fuente: Config Store / {lookup.field.value} / "
                f"versión {lookup.result.source_version}"
            )
        else:
            has_unavailable = True
            sections.append(f"{lookup.field.value}: información publicada no disponible.")
    body = "Información publicada para la cursada:\n" + "\n\n".join(sections)
    if has_unavailable:
        body += f"\n\n{human_referral}"
    return body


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
