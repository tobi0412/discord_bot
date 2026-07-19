"""A3 run context, graph state, and tool artifacts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AnyMessage
from langgraph.graph import add_messages
from pydantic import SkipValidation

from discord_bot.domain.config_update import (
    AdminDeferReason,
    ConfigStoreField,
    ConfigStoreFieldResult,
)
from discord_bot.domain.models import SubjectId
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.turn import SpecialistReply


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
