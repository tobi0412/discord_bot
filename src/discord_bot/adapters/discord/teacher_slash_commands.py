"""discord.py slash-command registration for the teacher command gateway."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import discord
from discord import app_commands

from discord_bot.adapters.discord.feedback_command_gateway import FeedbackCommandGateway
from discord_bot.adapters.discord.follow_up_command_gateway import FollowUpCommandGateway
from discord_bot.adapters.discord.memory_command_gateway import MemoryCommandGateway
from discord_bot.adapters.discord.teacher_command_gateway import TeacherCommandGateway
from discord_bot.adapters.discord.teacher_document_extraction import (
    TeacherDocumentRejected,
    extract_from_attachment,
)

MISSING_MATERIAL_REPLY = (
    "No recibí contenido: escribí el material en `contenido` o adjuntá un "
    "archivo .txt/.md en `archivo`."
)

ReplyFactory = Callable[[], Awaitable[str]]


def _guild_id(interaction: discord.Interaction) -> str | None:
    return str(interaction.guild_id) if interaction.guild_id else None


async def _run_ephemeral(
    interaction: discord.Interaction,
    reply_factory: ReplyFactory,
) -> None:
    await interaction.response.defer(ephemeral=True)
    reply = await reply_factory()
    await interaction.followup.send(reply, ephemeral=True)


def _interaction_role_ids(interaction: discord.Interaction) -> tuple[str, ...]:
    member = interaction.user
    roles = getattr(member, "roles", ())
    return tuple(str(role.id) for role in roles)


def register_teacher_commands(
    tree: app_commands.CommandTree,
    gateway: TeacherCommandGateway,
) -> None:
    """Register the teacher slash commands against the command tree."""

    @app_commands.command(
        name="actualizar-catedra",
        description="Proponer actualización de configuración oficial de la cátedra",
    )
    @app_commands.describe(texto="Texto con las novedades (fechas, reglas, modalidad)")
    async def actualizar_catedra(interaction: discord.Interaction, texto: str) -> None:
        await _run_ephemeral(
            interaction,
            lambda: gateway.handle_actualizar_catedra(
                guild_id=_guild_id(interaction),
                channel_id=str(interaction.channel_id),
                user_id=str(interaction.user.id),
                role_ids=_interaction_role_ids(interaction),
                text=texto,
            ),
        )

    @app_commands.command(
        name="confirmar-catedra",
        description="Confirmar campos de un borrador de configuración pendiente",
    )
    @app_commands.describe(
        borrador="Identificador del borrador",
        campos="Campos a publicar, separados por coma (dates,rules,modality,active_evaluables)",
    )
    async def confirmar_catedra(
        interaction: discord.Interaction,
        borrador: str,
        campos: str,
    ) -> None:
        await _run_ephemeral(
            interaction,
            lambda: gateway.handle_confirmar_catedra(
                guild_id=_guild_id(interaction),
                channel_id=str(interaction.channel_id),
                user_id=str(interaction.user.id),
                role_ids=_interaction_role_ids(interaction),
                draft_id=borrador,
                fields_raw=campos,
            ),
        )

    @app_commands.command(
        name="incorporar-material",
        description="Incorporar material pedagógico a la base de conocimiento",
    )
    @app_commands.describe(
        contenido="Texto del material (opcional si adjuntás un archivo)",
        fuente="Etiqueta de la fuente (opcional)",
        archivo="Documento .txt o .md con el material (opcional)",
    )
    async def incorporar_material(
        interaction: discord.Interaction,
        contenido: str | None = None,
        fuente: str | None = None,
        archivo: discord.Attachment | None = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        content = (contenido or "").strip()
        source_label = fuente
        if archivo is not None:
            extraction = await extract_from_attachment(archivo)
            if isinstance(extraction, TeacherDocumentRejected):
                await interaction.followup.send(extraction.body, ephemeral=True)
                return
            content = extraction.text
            source_label = fuente or extraction.source_label
        if not content:
            await interaction.followup.send(MISSING_MATERIAL_REPLY, ephemeral=True)
            return
        reply = await gateway.handle_incorporar_material(
            guild_id=_guild_id(interaction),
            channel_id=str(interaction.channel_id),
            user_id=str(interaction.user.id),
            role_ids=_interaction_role_ids(interaction),
            content=content,
            source_label=source_label,
        )
        await interaction.followup.send(reply, ephemeral=True)

    @app_commands.command(
        name="digest-feedback",
        description="Publicar el resumen de feedback voluntario en el canal de digest",
    )
    async def digest_feedback(interaction: discord.Interaction) -> None:
        await _run_ephemeral(
            interaction,
            lambda: gateway.handle_digest_feedback(
                guild_id=_guild_id(interaction),
                channel_id=str(interaction.channel_id),
                user_id=str(interaction.user.id),
                role_ids=_interaction_role_ids(interaction),
            ),
        )

    tree.add_command(actualizar_catedra)
    tree.add_command(confirmar_catedra)
    tree.add_command(incorporar_material)
    tree.add_command(digest_feedback)


def _register_seguimiento_command(
    tree: app_commands.CommandTree,
    gateway: FollowUpCommandGateway,
    *,
    name: str,
    description: str,
    enabled: bool,
) -> None:
    follow_up_enabled = enabled

    @app_commands.command(name=name, description=description)
    async def seguimiento(interaction: discord.Interaction) -> None:
        async def reply() -> str:
            return await gateway.handle_seguimiento(
                guild_id=_guild_id(interaction),
                user_id=str(interaction.user.id),
                enabled=follow_up_enabled,
            )

        await _run_ephemeral(interaction, reply)

    tree.add_command(seguimiento)


def register_follow_up_commands(
    tree: app_commands.CommandTree,
    gateway: FollowUpCommandGateway,
) -> None:
    """Register the student follow-up opt-in slash commands."""

    _register_seguimiento_command(
        tree,
        gateway,
        name="seguimiento-activar",
        description="Activar el seguimiento proactivo por DM para esta materia",
        enabled=True,
    )
    _register_seguimiento_command(
        tree,
        gateway,
        name="seguimiento-desactivar",
        description="Desactivar el seguimiento proactivo por DM para esta materia",
        enabled=False,
    )


def register_feedback_commands(
    tree: app_commands.CommandTree,
    gateway: FeedbackCommandGateway,
) -> None:
    """Register the student voluntary feedback slash command."""

    @app_commands.command(
        name="feedback",
        description="Enviar feedback anónimo sobre la cursada, el material o el asistente",
    )
    @app_commands.describe(
        mensaje="Tu comentario sobre la cursada, el material o el asistente",
    )
    async def feedback(interaction: discord.Interaction, mensaje: str) -> None:
        await _run_ephemeral(
            interaction,
            lambda: gateway.handle_feedback(
                guild_id=_guild_id(interaction),
                user_id=str(interaction.user.id),
                message=mensaje,
            ),
        )

    tree.add_command(feedback)


def register_memory_commands(
    tree: app_commands.CommandTree,
    gateway: MemoryCommandGateway,
) -> None:
    """Register the student memory slash commands (ephemeral replies only)."""

    @app_commands.command(
        name="mi-historial",
        description="Ver el resumen de tu memoria guardada para esta materia",
    )
    async def mi_historial(interaction: discord.Interaction) -> None:
        await _run_ephemeral(
            interaction,
            lambda: gateway.handle_mi_historial(
                guild_id=_guild_id(interaction),
                user_id=str(interaction.user.id),
            ),
        )

    @app_commands.command(
        name="borrar-historial",
        description="Borrar tu memoria guardada para esta materia",
    )
    async def borrar_historial(interaction: discord.Interaction) -> None:
        await _run_ephemeral(
            interaction,
            lambda: gateway.handle_borrar_historial(
                guild_id=_guild_id(interaction),
                user_id=str(interaction.user.id),
            ),
        )

    @app_commands.command(
        name="restablecer-perfil",
        description="Restablecer tu perfil y preferencias para esta materia",
    )
    async def restablecer_perfil(interaction: discord.Interaction) -> None:
        await _run_ephemeral(
            interaction,
            lambda: gateway.handle_restablecer_perfil(
                guild_id=_guild_id(interaction),
                user_id=str(interaction.user.id),
            ),
        )

    tree.add_command(mi_historial)
    tree.add_command(borrar_historial)
    tree.add_command(restablecer_perfil)
