"""Application-level prompt assembly for LLM-backed agents."""

from __future__ import annotations

from dataclasses import dataclass, field

from discord_bot.domain.ports.llm_client import LlmCompletionRequest


@dataclass(frozen=True, slots=True)
class AgentPrompt:
    """Named prompt areas before serializing to the LLM client port."""

    role_persona: str
    instruction: str
    constraints: tuple[str, ...]
    output_format: str
    user_input: str
    context: tuple[str, ...] = field(default_factory=tuple)
    examples: tuple[str, ...] = field(default_factory=tuple)

    def system_text(self) -> str:
        """Serialize static instructions into the system message."""
        return "".join(
            part
            for part in (
                self.role_persona,
                self.instruction,
                *self.constraints,
                self.output_format,
                *self.examples,
            )
            if part
        )

    def prompt_text(self) -> str:
        """Serialize dynamic context and the current user input."""
        return "\n\n".join((*self.context, self.user_input)).strip()

    def to_llm_request(self, *, logical_caller: str) -> LlmCompletionRequest:
        """Build the domain LLM request while preserving logical caller metadata."""
        return LlmCompletionRequest(
            prompt=self.prompt_text(),
            system=self.system_text(),
            logical_caller=logical_caller,
        )
