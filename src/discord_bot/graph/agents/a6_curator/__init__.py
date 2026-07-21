"""Public facade for the A6 knowledge curator and confirmation graph."""

from discord_bot.graph.agents.a6_curator.graph import (
    build_a6_confirmation_graph,
    build_a6_graph,
)
from discord_bot.graph.agents.a6_curator.nodes import (
    A6KnowledgeCurator,
    authorize_teacher_ingest,
)
from discord_bot.graph.agents.a6_curator.prompts import (
    confirmed_body,
    writer_unavailable_body,
)
from discord_bot.graph.agents.a6_curator.state import (
    DRAFT_TTL,
    A6ConfirmationContext,
    A6ConfirmationState,
    A6Curator,
    ProposeConfigOperations,
)

__all__ = [
    "A6ConfirmationContext",
    "A6ConfirmationState",
    "A6Curator",
    "A6KnowledgeCurator",
    "DRAFT_TTL",
    "ProposeConfigOperations",
    "authorize_teacher_ingest",
    "build_a6_confirmation_graph",
    "build_a6_graph",
    "confirmed_body",
    "writer_unavailable_body",
]
