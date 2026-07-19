"""Agent-local schemas for A6 curation and confirmation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Literal, Protocol, TypedDict

from pydantic import BaseModel, ConfigDict, Field

from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigUpdateConfirmationRequest,
    ConfigUpdateDraftCreated,
    TeacherIngestRequest,
    TeacherIngestResult,
)
from discord_bot.domain.models import (
    AssistanceMode,
    ConfigUpdateDraftId,
)
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.config_store_writer import ConfigStoreWriter

DRAFT_TTL = timedelta(hours=24)


class DatesProposal(BaseModel):
    field: Literal[ConfigStoreField.DATES]
    value: str = Field(min_length=1)
    source_fragment: str = Field(min_length=1)


class RulesProposal(BaseModel):
    field: Literal[ConfigStoreField.RULES]
    value: str = Field(min_length=1)
    source_fragment: str = Field(min_length=1)


class ModalityProposal(BaseModel):
    field: Literal[ConfigStoreField.MODALITY]
    value: str = Field(min_length=1)
    source_fragment: str = Field(min_length=1)


class ActiveEvaluableProposal(BaseModel):
    label: str = Field(min_length=1)
    assistance_mode_floor: AssistanceMode


class ActiveEvaluablesProposal(BaseModel):
    field: Literal[ConfigStoreField.ACTIVE_EVALUABLES]
    value: list[ActiveEvaluableProposal]
    source_fragment: str = Field(min_length=1)


ConfigFieldProposal = Annotated[
    DatesProposal | RulesProposal | ModalityProposal | ActiveEvaluablesProposal,
    Field(discriminator="field"),
]


class ProposeConfigFields(BaseModel):
    """Forced structured output for config proposals; never an executed tool."""

    model_config = ConfigDict(title="propose_config_fields")

    fields: list[ConfigFieldProposal]


class A6Curator(Protocol):
    """Extraction behavior required by the durable confirmation graph."""

    async def extract_config_update(
        self,
        *,
        request: TeacherIngestRequest,
        draft_id: ConfigUpdateDraftId,
        created_at: datetime,
    ) -> TeacherIngestResult: ...


@dataclass(frozen=True, slots=True)
class A6ConfirmationContext:
    """Trusted per-invoke values and collaborators; never checkpointed."""

    now: datetime
    curator: A6Curator
    config_store: ConfigStore
    config_store_writer: ConfigStoreWriter
    start_request: TeacherIngestRequest | None = None
    resume_request: ConfigUpdateConfirmationRequest | None = None


type A6TerminalReason = Literal["completed", "expired"]


class A6ConfirmationState(TypedDict, total=False):
    """Checkpointed A6 draft state."""

    draft_id: ConfigUpdateDraftId
    draft: ConfigUpdateDraftCreated | None
    resume_fields: tuple[str, ...]
    outcome: TeacherIngestResult | None
    terminal_reason: A6TerminalReason | None
