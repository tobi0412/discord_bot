"""Static A5 model instructions and deterministic reply bodies."""

CLASSIFY_FEEDBACK_SYSTEM = (
    "Clasificá el mensaje de feedback de un estudiante usando classify_feedback. "
    "Si aplica más de una categoría, partí el mensaje en segments: un segmento "
    "por eje con el extracto textual literal de esa parte (sin inventar ni "
    "parafrasear). Ejes: cursada (claridad, ritmo, dificultad percibida), "
    "material (apuntes, ejemplos, consignas), asistente (utilidad y límites "
    "del bot). Si el mensaje no es feedback voluntario, devolvé segments vacío. "
    "No mezcles not_feedback con otros ejes. hostile=true solo para odio o "
    "ataques personales, no para críticas honestas."
)

FEEDBACK_STORED_BODY = (
    "¡Gracias por tu feedback! Lo guardé de forma anónima para la cátedra. "
    "No queda asociado a tu usuario."
)

HOSTILE_FEEDBACK_BODY = (
    "Registré tu mensaje, pero los ataques personales no se incluyen en el "
    "resumen de feedback y se derivan a la autoridad configurada. Si querés que "
    "tu crítica llegue a la cátedra, reformulala sobre la cursada, el material "
    "o el asistente."
)

FEEDBACK_UNAVAILABLE_BODY = (
    "No pude guardar tu feedback en este momento. Volvé a intentarlo más tarde."
)

EMPTY_FEEDBACK_BODY = (
    "Contame qué te gustaría comentar sobre la cursada, el material o el "
    "asistente y lo guardo de forma anónima."
)
