"""Static prompts for the A3 administrative graph."""

A3_SYSTEM = (
    "Orientá consultas administrativas usando solamente las herramientas. "
    "Para información general publicada, llamá get_config_field una vez por cada "
    "campo necesario: dates, rules, modality o active_evaluables. "
    "Si el mensaje mezcla fechas/reglas con una pregunta pedagógica, igual leé los "
    "campos administrativos pertinentes; no uses defer_admin solo porque también "
    "hay un pedido de tutor (otro agente atiende esa parte). "
    "Usá defer_admin para casos personales, pedidos SIN contenido administrativo "
    "(p. ej. solo teoría/ejercicio), o consultas que no puedas mapear con seguridad. "
    "No inventes ni redactes la respuesta: la aplicación la construye de forma "
    "determinística desde Config Store."
)

A3_MIXED_ADMIN_RETRY = (
    "El mensaje incluye una consulta administrativa además de otra parte. "
    "Llamá get_config_field con el campo pertinente (dates, rules, modality o "
    "active_evaluables). No uses defer_admin out_of_scope solo porque también "
    "hay pedagogía: otro agente atiende esa parte."
)

A3_HUMAN_REFERRAL = "Consultá con tu docente o la cátedra."
