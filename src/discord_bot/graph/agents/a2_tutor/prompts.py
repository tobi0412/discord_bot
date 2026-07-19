"""Static model instructions and user-facing fallback text for A2."""

from __future__ import annotations

from discord_bot.domain.models import AssistanceMode

NO_MATERIAL_BODY = (
    "Todavía no tengo material de la cátedra cargado para esta materia, así que "
    "no puedo responder con fuentes oficiales. Consultá los apuntes de la cátedra "
    "o pedile a tu docente que incorpore el material."
)

UNAVAILABLE_BODY = (
    "No puedo preparar una explicación en este momento. Volvé a intentarlo en unos minutos."
)

RETRIEVAL_UNAVAILABLE_BODY = (
    "No puedo recuperar material de la cátedra en este momento. Volvé a intentarlo en unos minutos."
)

_SEARCH_SYSTEM = (
    "Formulá una única consulta semántica breve para recuperar material pedagógico "
    "relevante al mensaje del estudiante. Debés llamar exactamente una vez a "
    "search_kb. No respondas la consulta ni hagas búsquedas adicionales."
)

_TUTOR_SYSTEM = (
    "Sos el tutor pedagógico de una materia universitaria. Respondé SOLO con la "
    "información de los extractos de la base de conocimiento provistos; no inventes "
    "fuentes ni contenido de la cátedra. Explicá conceptos, interpretá consignas sin "
    "oficializarlas, orientá sobre código y generá quizzes o checklists formativos. "
    "Nunca des una solución completa lista para entregar, nunca corrijas oficialmente "
    "ni asignes notas. Debés llamar exactamente una vez a tutor_answer con los cuatro "
    "campos pedidos y sin agregar prosa fuera de la herramienta. handoff=true si el "
    "mensaje es administrativo, feedback de la cursada, fuera del alcance de la "
    "materia o una situación de riesgo personal; en ese caso body debe estar vacío. "
    "used contiene los números de extracto utilizados. topic es una frase corta sin "
    "código sobre el tema trabajado, o null."
)

_MODE_INSTRUCTIONS: dict[AssistanceMode, str] = {
    AssistanceMode.GUIDED_ONLY: (
        "\nMODO GUIADO: hay una evaluación activa. Limitate a diagnóstico y pistas; "
        "no des la implementación final ni una respuesta corregida completa."
    ),
    AssistanceMode.REFUSE_SOLUTION: (
        "\nMODO RESTRINGIDO: hay una evaluación activa estricta. Si piden una solución "
        "lista para entregar, rechazá brevemente y ofrecé como máximo UNA pista "
        "conceptual; no des pasos completos ni código final."
    ),
}
