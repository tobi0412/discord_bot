"""A2-local runtime context, graph state, artifacts, and output schemas."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, ConfigDict

from discord_bot.domain.kb import KbMaterial
from discord_bot.domain.models import AssistanceMode, SubjectId
from discord_bot.domain.ports.embedding_client import TextEmbeddingClient
from discord_bot.domain.ports.kb_store import KbStore
from discord_bot.domain.ports.vector_store import VectorStore
from discord_bot.domain.turn import SpecialistReply, ValidatedCode

DEFAULT_MAX_CHARS_PER_MATERIAL = 1500


@dataclass(frozen=True, slots=True)
class A2Context:
    """Per-invocation isolation key, model, and read-only retrieval dependencies."""

    subject_id: SubjectId
    chat_model: BaseChatModel
    kb_store: KbStore
    vector_store: VectorStore | None
    embedding_client: TextEmbeddingClient | None
    validated_code: ValidatedCode | None = None
    max_chars_per_material: int = DEFAULT_MAX_CHARS_PER_MATERIAL


@dataclass(frozen=True, slots=True)
class _SearchCompleted:
    materials: tuple[KbMaterial, ...]


@dataclass(frozen=True, slots=True)
class _SearchUnavailable:
    pass


_SearchOutcome = _SearchCompleted | _SearchUnavailable


class A2State(TypedDict, total=False):
    """Single-turn A2 state: input, retrieval artifact, and candidate reply."""

    message: str
    assistance_mode: AssistanceMode
    search_outcome: _SearchOutcome
    reply: SpecialistReply


class _SearchToolState(TypedDict):
    messages: list[BaseMessage]


class TutorAnswerArguments(BaseModel):
    """A2's single structured candidate answer (also the forced-output tool schema)."""

    model_config = ConfigDict(strict=True, title="tutor_answer")

    body: str
    handoff: bool
    used: list[int]
    topic: str | None
