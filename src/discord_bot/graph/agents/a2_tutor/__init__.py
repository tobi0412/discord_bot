"""Public facade for the A2 tutor agent package."""

from discord_bot.graph.agents.a2_tutor.graph import A2_RECURSION_LIMIT, A2TutorAgent, build_a2_graph
from discord_bot.graph.agents.a2_tutor.nodes import (
    MAX_TOPIC_CHARS,
    answer_node,
    collect_tool_results,
    critique_node,
    finalize_node,
    model_node,
    revise_node,
    route_after_collect,
    route_after_critique,
    route_after_model,
)
from discord_bot.graph.agents.a2_tutor.prompts import (
    NO_MATERIAL_BODY,
    RETRIEVAL_UNAVAILABLE_BODY,
    UNAVAILABLE_BODY,
    UNGROUNDED_BODY,
)
from discord_bot.graph.agents.a2_tutor.state import (
    DEFAULT_MAX_CHARS_PER_MATERIAL,
    MAX_SEARCH_ROUNDS,
    A2Context,
    A2State,
    CritiqueResult,
    TutorAnswerArguments,
)
from discord_bot.graph.agents.a2_tutor.tools import SEARCH_LIMIT, SearchKbArguments, search_kb

__all__ = [
    "A2_RECURSION_LIMIT",
    "DEFAULT_MAX_CHARS_PER_MATERIAL",
    "MAX_SEARCH_ROUNDS",
    "MAX_TOPIC_CHARS",
    "NO_MATERIAL_BODY",
    "RETRIEVAL_UNAVAILABLE_BODY",
    "SEARCH_LIMIT",
    "UNGROUNDED_BODY",
    "UNAVAILABLE_BODY",
    "A2Context",
    "A2State",
    "A2TutorAgent",
    "CritiqueResult",
    "SearchKbArguments",
    "TutorAnswerArguments",
    "answer_node",
    "build_a2_graph",
    "collect_tool_results",
    "critique_node",
    "finalize_node",
    "model_node",
    "revise_node",
    "route_after_collect",
    "route_after_critique",
    "route_after_model",
    "search_kb",
]
