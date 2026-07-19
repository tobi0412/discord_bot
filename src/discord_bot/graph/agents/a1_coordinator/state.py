"""A1 run context, graph state, and structured output schemas."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel, ConfigDict, SkipValidation

from discord_bot.domain.turn import (
    ActiveSpecialist,
    SpecialistReply,
    SpecialistSubTask,
)


@dataclass(frozen=True, slots=True)
class A1Decomposition:
    """Parallel specialist sub-tasks from one inbound message."""

    sub_tasks: tuple[SpecialistSubTask, ...]
    proposed_active_specialist: ActiveSpecialist

    def boundary_reply(self) -> SpecialistReply | None:
        return None

    def decomposition(
        self,
    ) -> tuple[tuple[SpecialistSubTask, ...], ActiveSpecialist] | None:
        return (self.sub_tasks, self.proposed_active_specialist)


@dataclass(frozen=True, slots=True)
class A1BoundaryReply:
    """Safe fallback when rules and the model cannot classify."""

    reply: SpecialistReply

    def boundary_reply(self) -> SpecialistReply | None:
        return self.reply

    def decomposition(
        self,
    ) -> tuple[tuple[SpecialistSubTask, ...], ActiveSpecialist] | None:
        return None


A1Result = A1Decomposition | A1BoundaryReply


class RouteToSpecialists(BaseModel):
    """Select specialist targets without rewriting the student's message."""

    model_config = ConfigDict(title="route_to_specialists")

    targets: list[ActiveSpecialist]


class _ChooseSubject(BaseModel):
    """Dynamic base for the per-DM candidate enum."""

    subject_id: str | None


@dataclass(frozen=True, slots=True)
class A1Context:
    """Run-scoped model dependency for one A1 routing invocation."""

    chat_model: Annotated[BaseChatModel, SkipValidation]


class A1Input(TypedDict):
    """Input accepted by the A1 routing graph."""

    message: str


class A1State(A1Input, total=False):
    """A1 routing hints, classified targets, and final decision."""

    heuristic_targets: tuple[ActiveSpecialist, ...]
    targets: tuple[ActiveSpecialist, ...]
    result: A1Result


class A1Output(TypedDict):
    """Output emitted by the A1 routing graph."""

    result: A1Result
