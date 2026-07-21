"""Agent-local schemas for A6 curation and confirmation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Literal, Protocol, TypedDict

from pydantic import BaseModel, Field

from discord_bot.domain.config_update import (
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


class ActivarEvaluableExtraction(BaseModel):
    kind: Literal["activar_evaluable"]
    label: str = Field(min_length=1)
    assistance_mode_floor: AssistanceMode | None = None
    source_fragment: str = Field(min_length=1)


class DesactivarEvaluableExtraction(BaseModel):
    kind: Literal["desactivar_evaluable"]
    label: str = Field(min_length=1)
    source_fragment: str = Field(min_length=1)


class AgregarFechaExtraction(BaseModel):
    kind: Literal["agregar_fecha"]
    line: str = Field(min_length=1)
    replace_all: bool = False
    source_fragment: str = Field(min_length=1)


class ActualizarReglasExtraction(BaseModel):
    kind: Literal["actualizar_reglas"]
    text: str = Field(min_length=1)
    replace_all: bool = False
    source_fragment: str = Field(min_length=1)


class ActualizarModalidadExtraction(BaseModel):
    kind: Literal["actualizar_modalidad"]
    text: str = Field(min_length=1)
    source_fragment: str = Field(min_length=1)


ConfigOperationExtraction = Annotated[
    ActivarEvaluableExtraction
    | DesactivarEvaluableExtraction
    | AgregarFechaExtraction
    | ActualizarReglasExtraction
    | ActualizarModalidadExtraction,
    Field(discriminator="kind"),
]


class ProposeConfigOperations(BaseModel):
    """Forced structured output for config operations; never an executed tool."""

    operations: list[ConfigOperationExtraction]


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
