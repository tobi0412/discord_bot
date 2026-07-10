"""Unit tests for application-level agent prompt assembly."""

from __future__ import annotations

from discord_bot.application.agent_prompt import AgentPrompt


def test_agent_prompt_keeps_static_instructions_separate_from_user_input() -> None:
    prompt = AgentPrompt(
        role_persona="Sos A2. ",
        instruction="Explicá usando material oficial. ",
        constraints=("Nunca inventes fuentes. ", "Nunca des una solución completa. "),
        output_format='Respondé JSON: {"body": str}. ',
        examples=('Ejemplo: {"body": "pista"}. ',),
        context=("Extractos de KB:\n[1] continuidad",),
        user_input="¿Me resolvés el ejercicio completo?",
    )

    request = prompt.to_llm_request(logical_caller="a2.tutor_answer")

    assert request.logical_caller == "a2.tutor_answer"
    assert request.system is not None
    assert "Sos A2" in request.system
    assert "Nunca inventes fuentes" in request.system
    assert 'Respondé JSON: {"body": str}' in request.system
    assert "¿Me resolvés el ejercicio completo?" not in request.system
    assert "Extractos de KB" in request.prompt
    assert "¿Me resolvés el ejercicio completo?" in request.prompt
