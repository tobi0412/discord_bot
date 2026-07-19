"""Public facade for the A2 tutor agent package."""

from discord_bot.graph.agents.a2_tutor.graph import A2TutorAgent, build_a2_graph
from discord_bot.graph.agents.a2_tutor.nodes import (
    MAX_TOPIC_CHARS,
    search_kb_node,
    tutor_answer_node,
)
from discord_bot.graph.agents.a2_tutor.prompts import (
    NO_MATERIAL_BODY,
    RETRIEVAL_UNAVAILABLE_BODY,
    UNAVAILABLE_BODY,
)
from discord_bot.graph.agents.a2_tutor.state import (
    DEFAULT_MAX_CHARS_PER_MATERIAL,
    A2Context,
    A2State,
    TutorAnswerArguments,
)
from discord_bot.graph.agents.a2_tutor.tools import SEARCH_LIMIT, SearchKbArguments, search_kb

__all__ = [
    "DEFAULT_MAX_CHARS_PER_MATERIAL",
    "MAX_TOPIC_CHARS",
    "NO_MATERIAL_BODY",
    "RETRIEVAL_UNAVAILABLE_BODY",
    "SEARCH_LIMIT",
    "UNAVAILABLE_BODY",
    "A2Context",
    "A2State",
    "A2TutorAgent",
    "SearchKbArguments",
    "TutorAnswerArguments",
    "build_a2_graph",
    "search_kb",
    "search_kb_node",
    "tutor_answer_node",
]
