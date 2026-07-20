"""A2-local runtime context, graph state, artifacts, and output schemas."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AnyMessage, BaseMessage
from langgraph.graph import add_messages
from pydantic import BaseModel, ConfigDict, SkipValidation

from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.models import AssistanceMode, SubjectId
from discord_bot.domain.ports.embedding_client import TextEmbeddingClient
from discord_bot.domain.ports.kb_store import KbStore
from discord_bot.domain.ports.vector_store import VectorStore
from discord_bot.domain.turn import SpecialistReply, ValidatedCode

DEFAULT_MAX_CHARS_PER_MATERIAL = 1500
MAX_SEARCH_ROUNDS = 3


@dataclass(frozen=True, slots=True)
class A2Context:
    """Per-invocation isolation key, model, and read-only retrieval dependencies."""

    subject_id: SubjectId
    chat_model: Annotated[BaseChatModel, SkipValidation]
    kb_store: Annotated[KbStore, SkipValidation]
    vector_store: Annotated[VectorStore | None, SkipValidation]
    embedding_client: Annotated[TextEmbeddingClient | None, SkipValidation]
    validated_code: ValidatedCode | None = None
    max_chars_per_material: int = DEFAULT_MAX_CHARS_PER_MATERIAL


@dataclass(frozen=True, slots=True)
class _SearchCompleted:
    materials: tuple[KbMaterial, ...]


@dataclass(frozen=True, slots=True)
class _SearchUnavailable:
    pass


_SearchOutcome = _SearchCompleted | _SearchUnavailable


@dataclass(frozen=True, slots=True)
class CritiqueResult:
    """Deterministic critique of one tutor draft (pass or single failure reason)."""

    passed: bool
    reason: str | None = None


class TutorAnswerArguments(BaseModel):
    """A2's single structured candidate answer (also the forced-output tool schema)."""

    model_config = ConfigDict(strict=True)

    body: str
    handoff: bool
    used: list[int]
    topic: str | None


class A2State(TypedDict, total=False):
    """Bounded ReAct retrieval state plus light reflection scratch."""

    messages: Annotated[list[AnyMessage], add_messages]
    message: str
    assistance_mode: AssistanceMode
    search_count: int
    materials: tuple[KbMaterial, ...]
    retrieval_unavailable: bool
    draft: TutorAnswerArguments | None
    critique: CritiqueResult | None
    revise_used: bool
    reply: SpecialistReply


class _SearchToolState(TypedDict):
    messages: list[BaseMessage]
