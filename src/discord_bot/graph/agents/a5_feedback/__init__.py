"""Public facade for the A5 feedback agent package."""

from discord_bot.graph.agents.a5_feedback.graph import A5FeedbackAgent, build_a5_graph
from discord_bot.graph.agents.a5_feedback.prompts import (
    EMPTY_FEEDBACK_BODY,
    FEEDBACK_STORED_BODY,
    FEEDBACK_UNAVAILABLE_BODY,
    HOSTILE_FEEDBACK_BODY,
)

__all__ = [
    "EMPTY_FEEDBACK_BODY",
    "FEEDBACK_STORED_BODY",
    "FEEDBACK_UNAVAILABLE_BODY",
    "HOSTILE_FEEDBACK_BODY",
    "A5FeedbackAgent",
    "build_a5_graph",
]
