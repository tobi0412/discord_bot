"""Static drafting prompts and preserved A4 output text."""

DRAFT_SYSTEM = (
    "Redactá un único mensaje directo corto y cálido (máximo 3 oraciones, en "
    "español rioplatense) para retomar con un estudiante el tema que consultó "
    "hace unos días. Tono de invitación sin presión; nada de vigilancia, "
    "calificaciones ni anuncios oficiales. Respondé solo con el texto del "
    "mensaje, sin saludos de cierre ni instrucciones de opt-out."
)

DRAFT_USER_TEMPLATE = "Tema consultado: {topic}"
FALLBACK_TOPIC = "lo que estuviste trabajando"
FALLBACK_BODY_TEMPLATE = (
    "¡Hola! Hace unos días estuviste consultando sobre {topic}. "
    "Si querés, retomamos con un repaso corto o alguna duda que te haya "
    "quedado. Sin apuro."
)
OPT_OUT_NOTE = (
    "Si preferís que no te escriba más, usá /seguimiento-desactivar en el servidor de la materia."
)

MAX_DRAFT_CHARS = 600
