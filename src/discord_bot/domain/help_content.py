"""User-facing help copy shared by /ayuda and the guild-owner welcome DM.

Pure domain module: string constants and composition only — no I/O, no SDK
imports. The fallback channel names mirror the provisioning constants in
``adapters/discord/guild_provisioning.py`` (domain cannot import adapters, and
those names are fixed by provisioning).
"""

from __future__ import annotations

_STUDENT_CHANNEL_FALLBACK_NAME = "bot-estudiantes"
_TEACHER_MATERIAL_CHANNEL_FALLBACK_NAME = "bot-material-docente"
_TEACHER_DIGEST_CHANNEL_FALLBACK_NAME = "bot-feedback-docente"
_TEACHER_CRISIS_CHANNEL_FALLBACK_NAME = "bot-crisis-docente"

_LIMITS_SECTION = (
    "**Lo que no hago**\n"
    "No corrijo ni califico trabajos, y no doy soluciones completas listas "
    "para entregar: te guío para que llegues por tu cuenta."
)

_STUDENT_COMMANDS_SECTION = (
    "**Comandos**\n"
    "- /feedback — enviá feedback anónimo sobre la cursada, el material o el asistente.\n"
    "- /mi-historial — mirá el resumen mínimo que guardo de tus sesiones.\n"
    "- /borrar-historial — borrá tu memoria de esta materia.\n"
    "- /restablecer-perfil — restablecé tu perfil y preferencias.\n"
    "- /seguimiento-activar y /seguimiento-desactivar — activá o desactivá el "
    "repaso proactivo por DM."
)

_STAFF_COMMANDS_SECTION = (
    "**Comandos para docentes**\n"
    "- /actualizar-catedra — proponé actualizaciones de la configuración oficial "
    "(fechas, reglas, modalidad) y confirmá con botones.\n"
    "- /incorporar-material — sumá material pedagógico a la base de conocimiento "
    "del curso.\n"
    "- /digest-feedback — publicá el resumen del feedback voluntario en el canal "
    "de digest.\n"
    f"Usalos en #{_TEACHER_MATERIAL_CHANNEL_FALLBACK_NAME}."
)


def _channel_ref(channel_id: str | None, *, fallback_name: str) -> str:
    """Render a real channel mention when the id is known, else the plain name."""
    if channel_id is None:
        return f"#{fallback_name}"
    return f"<#{channel_id}>"


def _how_it_works(student_channel: str) -> str:
    return (
        "**Cómo funciona el bot**\n"
        "Soy el asistente de la materia: respondo preguntas de contenido y "
        "consultas administrativas según el material y la configuración que "
        "publica la cátedra.\n\n"
        "**Dónde usarlo**\n"
        f"- Mencioná al bot con @ en {student_channel} para preguntas de la "
        "materia. Las respuestas son públicas para el curso.\n"
        "- Por DM puedo seguir tus consultas en privado. Con /cambiar-materia "
        "(solo por DM) elegís a qué materia van tus mensajes.\n"
        "- Si todavía no tenés el rol **Estudiante**, enviá tu mail "
        "institucional en #verificaciones."
    )


def ayuda_reply(*, is_staff: bool, student_channel_id: str | None) -> str:
    """Compose the ephemeral /ayuda reply; staff additionally see teacher commands."""
    student_channel = _channel_ref(student_channel_id, fallback_name=_STUDENT_CHANNEL_FALLBACK_NAME)
    sections = [
        _how_it_works(student_channel),
        _LIMITS_SECTION,
        _STUDENT_COMMANDS_SECTION,
    ]
    if is_staff:
        sections.append(_STAFF_COMMANDS_SECTION)
    return "\n\n".join(sections)


def welcome_dm_body(
    *,
    guild_name: str,
    student_channel_id: str | None,
    teacher_material_channel_id: str | None,
) -> str:
    """Compose the onboarding DM sent to the guild owner after provisioning."""
    student_channel = _channel_ref(student_channel_id, fallback_name=_STUDENT_CHANNEL_FALLBACK_NAME)
    teacher_material_channel = _channel_ref(
        teacher_material_channel_id,
        fallback_name=_TEACHER_MATERIAL_CHANNEL_FALLBACK_NAME,
    )
    return (
        f"¡Hola! Gracias por invitarme a **{guild_name}**.\n\n"
        "**Ya dejé configurado el servidor:** creé (o reutilicé) los canales "
        "#bienvenida, #verificaciones, #bot-estudiantes, #bot-material-docente, "
        "#bot-feedback-docente y #bot-crisis-docente, junto con los roles "
        "**Estudiante**, **Docente** y **Ayudante**.\n\n"
        "**Próximos pasos**\n"
        "1. Asignale el rol **Docente** al equipo de la cátedra (y **Ayudante** "
        "a quienes colaboran).\n"
        "2. Publicá la configuración oficial con /actualizar-catedra en "
        f"{teacher_material_channel}.\n"
        "3. Indexá material pedagógico con /incorporar-material.\n"
        "4. Cuando un estudiante envíe su mail institucional en "
        "#verificaciones, asignale el rol **Estudiante**.\n\n"
        "**Cómo funciono**\n"
        "Respondo preguntas de contenido y consultas administrativas cuando me "
        f"mencionan en {student_channel}; las respuestas son públicas para el "
        "curso. No corrijo ni califico trabajos, y no doy soluciones completas "
        "listas para entregar. Los estudiantes también cuentan con comandos de "
        "memoria, seguimiento por DM y feedback anónimo.\n\n"
        "Para ver la guía completa dentro del servidor, usá /ayuda."
    )


def resync_blocked_section(
    reason: str,
    *,
    teacher_material_channel_id: str | None,
    teacher_digest_channel_id: str | None,
    teacher_crisis_channel_id: str | None,
) -> str:
    """Compose the welcome-DM warning shown when the surface re-sync was blocked."""
    if reason == "role_hierarchy":
        problem = (
            "mi rol quedó por debajo de los roles del curso. Subí mi rol por "
            "encima de **Estudiante**, **Docente** y **Ayudante** en Ajustes "
            "del servidor → Roles."
        )
    else:
        material = _channel_ref(
            teacher_material_channel_id,
            fallback_name=_TEACHER_MATERIAL_CHANNEL_FALLBACK_NAME,
        )
        digest = _channel_ref(
            teacher_digest_channel_id,
            fallback_name=_TEACHER_DIGEST_CHANNEL_FALLBACK_NAME,
        )
        crisis = _channel_ref(
            teacher_crisis_channel_id,
            fallback_name=_TEACHER_CRISIS_CHANNEL_FALLBACK_NAME,
        )
        # Spanish list convention: "X, Y y Z" (matches the rest of the module).
        channels = f"{material}, {digest} y {crisis}"
        problem = (
            "no puedo ver algunos canales del curso (suele pasar después de "
            "expulsarme y reinvitarme: los permisos quedan apuntando a mi rol "
            f"anterior). Dale **Ver canal** a mi rol en {channels}."
        )
    return (
        "**Atención: quedó un paso pendiente.** Al reconfigurar el servidor "
        f"encontré un problema: {problem} Lo vuelvo a intentar en cada "
        "reinicio o reinvitación."
    )
