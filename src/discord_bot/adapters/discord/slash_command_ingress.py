"""Deep Discord slash-command ingress — defer, resolve subject, invoke port, reply."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import discord
from discord import app_commands

from discord_bot.adapters.discord._course_roles import (
    STAFF_SLASH_COMMAND_PERMISSIONS,
    STUDENT_SLASH_COMMAND_PERMISSIONS,
)
from discord_bot.adapters.discord._subject_lookup import subject_for_guild_or_none
from discord_bot.adapters.discord.config_draft_buttons import (
    embed_for_config_reply,
    handle_config_draft_component,
    view_for_config_reply,
)
from discord_bot.adapters.discord.crisis_thread_buttons import handle_crisis_thread_component
from discord_bot.adapters.discord.memory_confirm_buttons import (
    ACTION_BORRAR,
    ACTION_PERFIL,
    BORRAR_CONFIRM_PROMPT,
    PERFIL_CONFIRM_PROMPT,
    build_memory_confirm_view,
    handle_memory_confirm_component,
)
from discord_bot.adapters.discord.subject_switch_command_gateway import (
    SUBJECT_SWITCH_NO_ELIGIBLE_REPLY,
    SubjectSwitchCommandGateway,
    filter_options_by_prefix,
)
from discord_bot.adapters.discord.teacher_command_gateway import TeacherCommandGateway
from discord_bot.adapters.discord.teacher_document_extraction import (
    TeacherDocumentRejected,
    resolve_teacher_text_and_attachment,
)
from discord_bot.domain.crisis import (
    CRISIS_ESCALATION_LEVELS,
    CRISIS_SUPPORT_BODY,
    CrisisPackage,
)
from discord_bot.domain.discord_markup import discord_timestamp
from discord_bot.domain.help_content import ayuda_reply
from discord_bot.domain.models import OriginVisibility, UserId
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.feedback_intake import FeedbackIntake
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.ports.student_memory_admin import StudentMemoryAdmin
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.turn import StmSnapshot

FOLLOW_UP_UNREGISTERED_REPLY = (
    "Este servidor no está registrado para ninguna materia; no puedo cambiar "
    "tu preferencia de seguimiento."
)
FOLLOW_UP_ENABLED_REPLY = (
    "Listo: activaste el seguimiento. Puedo escribirte por DM con un repaso "
    "corto unos días después de tus consultas. Lo desactivás cuando quieras "
    "con /seguimiento-desactivar."
)
FOLLOW_UP_DISABLED_REPLY = (
    "Listo: desactivaste el seguimiento. No te voy a escribir de forma "
    "proactiva. Podés reactivarlo con /seguimiento-activar."
)

MEMORY_UNREGISTERED_REPLY = (
    "Este servidor no está registrado para ninguna materia; no puedo acceder a tu memoria."
)
NO_MEMORY_REPLY = (
    "No tengo memoria guardada tuya para esta materia. Solo guardo un resumen "
    "mínimo de tus sesiones recientes, nunca tus mensajes completos."
)
MEMORY_CLEARED_REPLY = (
    "Listo: borré tu memoria de esta materia. La próxima conversación arranca de cero."
)
PROFILE_RESET_REPLY = (
    "Listo: restablecí tu perfil para esta materia a los valores por defecto "
    "(incluye tus preferencias de seguimiento por DM)."
)

FEEDBACK_UNREGISTERED_REPLY = (
    "Este servidor no está registrado para ninguna materia; no puedo recibir tu feedback aquí."
)
FEEDBACK_EMPTY_REPLY = (
    "Contame qué te gustaría comentar sobre la cursada, el material o el "
    "asistente y lo guardo de forma anónima."
)
FEEDBACK_UNAVAILABLE_REPLY = (
    "No pude guardar tu feedback en este momento. Volvé a intentarlo más tarde."
)

MISSING_MATERIAL_REPLY = (
    "No recibí contenido: escribí el material en `contenido` o adjuntá un "
    "archivo .txt/.md/.pdf/.docx en `archivo`."
)
MISSING_CATEDRA_REPLY = (
    "No recibí contenido: escribí las novedades en `texto` o adjuntá un "
    "archivo .txt/.md/.pdf/.docx en `archivo`."
)
TEACHER_ATTACHMENT_HELP = "Documento .txt, .md, .pdf o .docx (opcional)"
AYUDA_UNREGISTERED_REPLY = (
    "Este servidor no está registrado para ninguna materia; todavía no puedo "
    "mostrarte la guía de uso."
)

_FEEDBACK_COMMAND_PREFIX = "/feedback "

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


def _summary_reply(snapshot: StmSnapshot) -> str:
    lines = ["Esto es lo que recuerdo de vos en esta materia:"]
    if snapshot.active_intent:
        lines.append(f"- Último tema de consulta: {snapshot.active_intent}")
    if snapshot.active_specialist is not None:
        specialist_names = {
            "a2": "tutoría pedagógica",
            "a3": "consultas administrativas",
            "a5": "feedback de la cursada",
        }
        label = specialist_names.get(
            snapshot.active_specialist.value, snapshot.active_specialist.value
        )
        lines.append(f"- Conversación activa: {label}")
    if snapshot.last_turn_at is not None:
        lines.append(f"- Última interacción: {discord_timestamp(snapshot.last_turn_at, style='R')}")
    if len(lines) == 1:
        return NO_MEMORY_REPLY
    lines.append("Podés borrar esto cuando quieras con /borrar-historial.")
    return "\n".join(lines)


class SlashCommandIngress:
    """Single ingress for Discord slash commands: defer, resolve subject, reply.

    Owns guild-scoped student commands (follow-up, memory, feedback), teacher
    command registration, and DM-only subject switch registration. Domain-heavy
    teacher and subject-switch handlers stay on their dedicated gateways; this
    module absorbs the repeated shallow glue.
    """

    def __init__(
        self,
        *,
        subject_registry: SubjectRegistry,
        follow_up_store: FollowUpStore,
        safety_classifier: SafetyClassifier,
        crisis_escalation: CrisisEscalation,
        feedback_intake: FeedbackIntake,
        memory_admin: StudentMemoryAdmin,
        teacher_gateway: TeacherCommandGateway,
        subject_switch_gateway: SubjectSwitchCommandGateway,
    ) -> None:
        self._subject_registry = subject_registry
        self._follow_up_store = follow_up_store
        self._safety_classifier = safety_classifier
        self._crisis_escalation = crisis_escalation
        self._feedback_intake = feedback_intake
        self._admin = memory_admin
        self._teacher_gateway = teacher_gateway
        self._subject_switch_gateway = subject_switch_gateway

    async def handle_seguimiento(
        self,
        *,
        guild_id: str | None,
        user_id: str,
        enabled: bool,
    ) -> str:
        if guild_id is None:
            return FOLLOW_UP_UNREGISTERED_REPLY
        subject_id = await subject_for_guild_or_none(self._subject_registry, guild_id)
        if subject_id is None:
            return FOLLOW_UP_UNREGISTERED_REPLY
        await self._follow_up_store.set_follow_up(
            user_id=UserId(user_id),
            subject_id=subject_id,
            enabled=enabled,
            dm_contactable=enabled,
        )
        return FOLLOW_UP_ENABLED_REPLY if enabled else FOLLOW_UP_DISABLED_REPLY

    async def handle_mi_historial(self, *, guild_id: str | None, user_id: str) -> str:
        subject_id = await subject_for_guild_or_none(self._subject_registry, guild_id)
        if subject_id is None:
            return MEMORY_UNREGISTERED_REPLY
        snapshot = await self._admin.summary(user_id=UserId(user_id), subject_id=subject_id)
        if snapshot is None:
            return NO_MEMORY_REPLY
        return _summary_reply(snapshot)

    async def handle_borrar_historial(self, *, guild_id: str | None, user_id: str) -> str:
        subject_id = await subject_for_guild_or_none(self._subject_registry, guild_id)
        if subject_id is None:
            return MEMORY_UNREGISTERED_REPLY
        await self._admin.clear(user_id=UserId(user_id), subject_id=subject_id)
        return MEMORY_CLEARED_REPLY

    async def handle_restablecer_perfil(self, *, guild_id: str | None, user_id: str) -> str:
        subject_id = await subject_for_guild_or_none(self._subject_registry, guild_id)
        if subject_id is None:
            return MEMORY_UNREGISTERED_REPLY
        await self._follow_up_store.reset_preferences(
            user_id=UserId(user_id), subject_id=subject_id
        )
        return PROFILE_RESET_REPLY

    async def handle_feedback(
        self,
        *,
        guild_id: str | None,
        user_id: str,
        message: str,
    ) -> str:
        subject_id = await subject_for_guild_or_none(self._subject_registry, guild_id)
        if subject_id is None:
            return FEEDBACK_UNREGISTERED_REPLY

        body = message.strip()
        if not body:
            return FEEDBACK_EMPTY_REPLY

        safety = await self._safety_classifier.classify(message=body)
        crisis_level = safety.assigned_crisis_level()
        if crisis_level is None:
            return FEEDBACK_UNAVAILABLE_REPLY

        if crisis_level in CRISIS_ESCALATION_LEVELS:
            await self._crisis_escalation.escalate(
                CrisisPackage(
                    subject_id=subject_id,
                    user_id=UserId(user_id),
                    crisis_level=crisis_level,
                    origin_visibility=OriginVisibility.PUBLIC,
                    occurred_at=datetime.now(UTC),
                    trigger_message=body,
                    bot_response=CRISIS_SUPPORT_BODY,
                    session_transcript=body,
                )
            )
            return CRISIS_SUPPORT_BODY

        reply = await self._feedback_intake.handle(
            subject_id=subject_id,
            message=f"{_FEEDBACK_COMMAND_PREFIX}{body}",
        )
        if not reply.body:
            return FEEDBACK_UNAVAILABLE_REPLY
        return reply.body

    async def handle_ayuda(
        self,
        *,
        guild_id: str | None,
        role_ids: tuple[str, ...],
    ) -> str:
        subject_id = await subject_for_guild_or_none(self._subject_registry, guild_id)
        if subject_id is None:
            return AYUDA_UNREGISTERED_REPLY
        registration = await self._subject_registry.registration_for_subject(subject_id)
        if registration is None:
            return AYUDA_UNREGISTERED_REPLY
        staff_role_ids = {
            str(registration.teacher_role_id),
            str(registration.assistant_role_id),
        }
        is_staff = any(role_id in staff_role_ids for role_id in role_ids)
        return ayuda_reply(
            is_staff=is_staff,
            student_channel_id=str(registration.student_public_channel_id),
        )

    def register_guild_commands(self, tree: app_commands.CommandTree) -> None:
        """Register guild-scoped slash commands (teacher + student)."""
        self.register_teacher_commands(tree)
        self.register_follow_up_commands(tree)
        self.register_feedback_commands(tree)
        self.register_memory_commands(tree)
        self.register_help_command(tree)

    def register_dm_commands(self, tree: app_commands.CommandTree) -> None:
        """Register DM-only slash commands (ADR-0005 ordering)."""
        self.register_subject_switch_command(tree)

    async def handle_component_interaction(self, interaction: discord.Interaction) -> bool:
        """Route component interactions owned by this ingress. True if handled."""
        if await handle_memory_confirm_component(
            interaction,
            on_borrar=lambda guild_id, user_id: self.handle_borrar_historial(
                guild_id=guild_id,
                user_id=user_id,
            ),
            on_perfil=lambda guild_id, user_id: self.handle_restablecer_perfil(
                guild_id=guild_id,
                user_id=user_id,
            ),
        ):
            return True
        if await handle_config_draft_component(
            interaction,
            gateway=self._teacher_gateway,
        ):
            return True
        return await handle_crisis_thread_component(
            interaction,
            subject_registry=self._subject_registry,
            crisis_escalation=self._crisis_escalation,
        )

    def register_teacher_commands(self, tree: app_commands.CommandTree) -> None:
        gateway = self._teacher_gateway

        @app_commands.command(
            name="actualizar-catedra",
            description="Proponer actualización de configuración oficial de la cátedra",
        )
        @app_commands.default_permissions(STAFF_SLASH_COMMAND_PERMISSIONS)
        @app_commands.describe(
            texto="Novedades (fechas, reglas, modalidad); opcional si hay archivo",
            archivo=TEACHER_ATTACHMENT_HELP,
        )
        async def actualizar_catedra(
            interaction: discord.Interaction,
            texto: str | None = None,
            archivo: discord.Attachment | None = None,
        ) -> None:
            await interaction.response.defer(ephemeral=True)
            resolved = await resolve_teacher_text_and_attachment(
                inline_text=texto,
                attachment=archivo,
            )
            if resolved is None:
                await interaction.followup.send(MISSING_CATEDRA_REPLY, ephemeral=True)
                return
            if isinstance(resolved, TeacherDocumentRejected):
                await interaction.followup.send(resolved.body, ephemeral=True)
                return
            reply = await gateway.handle_actualizar_catedra(
                guild_id=_guild_id(interaction),
                channel_id=str(interaction.channel_id),
                user_id=str(interaction.user.id),
                role_ids=_interaction_role_ids(interaction),
                text=resolved.text,
            )
            config_view = view_for_config_reply(reply)
            config_embed = embed_for_config_reply(reply)
            if config_embed is not None and config_view is not None:
                await interaction.followup.send(
                    ephemeral=True,
                    embed=config_embed,
                    view=config_view,
                )
            elif config_embed is not None:
                await interaction.followup.send(ephemeral=True, embed=config_embed)
            elif config_view is not None:
                await interaction.followup.send(
                    reply.body,
                    ephemeral=True,
                    view=config_view,
                )
            else:
                await interaction.followup.send(reply.body, ephemeral=True)

        @app_commands.command(
            name="incorporar-material",
            description="Incorporar material pedagógico a la base de conocimiento",
        )
        @app_commands.default_permissions(STAFF_SLASH_COMMAND_PERMISSIONS)
        @app_commands.describe(
            contenido="Texto del material (opcional si adjuntás un archivo)",
            fuente="Etiqueta de la fuente (opcional)",
            archivo=TEACHER_ATTACHMENT_HELP,
        )
        async def incorporar_material(
            interaction: discord.Interaction,
            contenido: str | None = None,
            fuente: str | None = None,
            archivo: discord.Attachment | None = None,
        ) -> None:
            await interaction.response.defer(ephemeral=True)
            resolved = await resolve_teacher_text_and_attachment(
                inline_text=contenido,
                attachment=archivo,
            )
            if resolved is None:
                await interaction.followup.send(MISSING_MATERIAL_REPLY, ephemeral=True)
                return
            if isinstance(resolved, TeacherDocumentRejected):
                await interaction.followup.send(resolved.body, ephemeral=True)
                return
            reply = await gateway.handle_incorporar_material(
                guild_id=_guild_id(interaction),
                channel_id=str(interaction.channel_id),
                user_id=str(interaction.user.id),
                role_ids=_interaction_role_ids(interaction),
                content=resolved.text,
                source_label=fuente or resolved.source_label,
            )
            await interaction.followup.send(reply, ephemeral=True)

        @app_commands.command(
            name="digest-feedback",
            description="Publicar el resumen de feedback voluntario en el canal de digest",
        )
        @app_commands.default_permissions(STAFF_SLASH_COMMAND_PERMISSIONS)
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
        tree.add_command(incorporar_material)
        tree.add_command(digest_feedback)

    def register_follow_up_commands(self, tree: app_commands.CommandTree) -> None:
        self._register_seguimiento_command(
            tree,
            name="seguimiento-activar",
            description="Activar el seguimiento proactivo por DM para esta materia",
            enabled=True,
        )
        self._register_seguimiento_command(
            tree,
            name="seguimiento-desactivar",
            description="Desactivar el seguimiento proactivo por DM para esta materia",
            enabled=False,
        )

    def _register_seguimiento_command(
        self,
        tree: app_commands.CommandTree,
        *,
        name: str,
        description: str,
        enabled: bool,
    ) -> None:
        follow_up_enabled = enabled
        ingress = self

        @app_commands.command(name=name, description=description)
        @app_commands.default_permissions(STUDENT_SLASH_COMMAND_PERMISSIONS)
        async def seguimiento(interaction: discord.Interaction) -> None:
            async def reply() -> str:
                return await ingress.handle_seguimiento(
                    guild_id=_guild_id(interaction),
                    user_id=str(interaction.user.id),
                    enabled=follow_up_enabled,
                )

            await _run_ephemeral(interaction, reply)

        tree.add_command(seguimiento)

    def register_feedback_commands(self, tree: app_commands.CommandTree) -> None:
        ingress = self

        @app_commands.command(
            name="feedback",
            description="Enviar feedback anónimo sobre la cursada, el material o el asistente",
        )
        @app_commands.default_permissions(STUDENT_SLASH_COMMAND_PERMISSIONS)
        @app_commands.describe(
            mensaje="Tu comentario sobre la cursada, el material o el asistente",
        )
        async def feedback(interaction: discord.Interaction, mensaje: str) -> None:
            await _run_ephemeral(
                interaction,
                lambda: ingress.handle_feedback(
                    guild_id=_guild_id(interaction),
                    user_id=str(interaction.user.id),
                    message=mensaje,
                ),
            )

        tree.add_command(feedback)

    def register_memory_commands(self, tree: app_commands.CommandTree) -> None:
        ingress = self

        @app_commands.command(
            name="mi-historial",
            description="Ver el resumen de tu memoria guardada para esta materia",
        )
        @app_commands.default_permissions(STUDENT_SLASH_COMMAND_PERMISSIONS)
        async def mi_historial(interaction: discord.Interaction) -> None:
            await _run_ephemeral(
                interaction,
                lambda: ingress.handle_mi_historial(
                    guild_id=_guild_id(interaction),
                    user_id=str(interaction.user.id),
                ),
            )

        @app_commands.command(
            name="borrar-historial",
            description="Borrar tu memoria guardada para esta materia",
        )
        @app_commands.default_permissions(STUDENT_SLASH_COMMAND_PERMISSIONS)
        async def borrar_historial(interaction: discord.Interaction) -> None:
            guild_id = _guild_id(interaction)
            subject_id = await subject_for_guild_or_none(ingress._subject_registry, guild_id)
            if subject_id is None:
                await interaction.response.send_message(
                    MEMORY_UNREGISTERED_REPLY,
                    ephemeral=True,
                )
                return
            await interaction.response.send_message(
                BORRAR_CONFIRM_PROMPT,
                ephemeral=True,
                view=build_memory_confirm_view(
                    action=ACTION_BORRAR,
                    guild_id=guild_id or "",
                    user_id=str(interaction.user.id),
                ),
            )

        @app_commands.command(
            name="restablecer-perfil",
            description="Restablecer tu perfil y preferencias para esta materia",
        )
        @app_commands.default_permissions(STUDENT_SLASH_COMMAND_PERMISSIONS)
        async def restablecer_perfil(interaction: discord.Interaction) -> None:
            guild_id = _guild_id(interaction)
            subject_id = await subject_for_guild_or_none(ingress._subject_registry, guild_id)
            if subject_id is None:
                await interaction.response.send_message(
                    MEMORY_UNREGISTERED_REPLY,
                    ephemeral=True,
                )
                return
            await interaction.response.send_message(
                PERFIL_CONFIRM_PROMPT,
                ephemeral=True,
                view=build_memory_confirm_view(
                    action=ACTION_PERFIL,
                    guild_id=guild_id or "",
                    user_id=str(interaction.user.id),
                ),
            )

        tree.add_command(mi_historial)
        tree.add_command(borrar_historial)
        tree.add_command(restablecer_perfil)

    def register_help_command(self, tree: app_commands.CommandTree) -> None:
        ingress = self

        # No default_permissions marker: /ayuda is safe for everyone (including
        # unverified members) and staff roles lack pin_messages by design.
        @app_commands.command(
            name="ayuda",
            description="Ver cómo funciona el bot y qué comandos tenés disponibles",
        )
        async def ayuda(interaction: discord.Interaction) -> None:
            await _run_ephemeral(
                interaction,
                lambda: ingress.handle_ayuda(
                    guild_id=_guild_id(interaction),
                    role_ids=_interaction_role_ids(interaction),
                ),
            )

        tree.add_command(ayuda)

    def register_subject_switch_command(self, tree: app_commands.CommandTree) -> None:
        gateway = self._subject_switch_gateway

        async def materia_autocomplete(
            interaction: discord.Interaction,
            current: str,
        ) -> list[app_commands.Choice[str]]:
            options = await gateway.eligible_options(str(interaction.user.id))
            filtered = filter_options_by_prefix(options, prefix=current)
            return [
                app_commands.Choice(name=str(display_name), value=str(subject_id))
                for subject_id, display_name in filtered
            ]

        @app_commands.command(
            name="cambiar-materia",
            description="Cambiar la materia a la que se dirigen tus mensajes por DM",
        )
        @app_commands.default_permissions(STUDENT_SLASH_COMMAND_PERMISSIONS)
        @app_commands.describe(materia="Materia para tus mensajes por DM")
        @app_commands.autocomplete(materia=materia_autocomplete)
        @app_commands.allowed_contexts(guilds=False, dms=True, private_channels=True)
        async def cambiar_materia(interaction: discord.Interaction, materia: str) -> None:
            await interaction.response.defer(ephemeral=True)
            options = await gateway.eligible_options(str(interaction.user.id))
            if not options:
                await interaction.followup.send(SUBJECT_SWITCH_NO_ELIGIBLE_REPLY, ephemeral=True)
                return
            reply = await gateway.bind(user_id=str(interaction.user.id), subject_id=materia)
            await interaction.followup.send(reply, ephemeral=True)

        tree.add_command(cambiar_materia)
