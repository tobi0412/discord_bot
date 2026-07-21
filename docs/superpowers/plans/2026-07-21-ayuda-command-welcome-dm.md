# /ayuda Command + Guild-Owner Welcome DM Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a guild-scoped, role-adaptive `/ayuda` slash command that explains how the bot works, and send an onboarding welcome DM to the guild owner when the bot joins a server.

**Architecture:** Shared Spanish copy lives in a new pure module `domain/help_content.py` (domain, because import-linter forbids `application → adapters` and both surfaces need it — precedent: `domain/fail_closed_reply.py`). `/ayuda` is registered in the existing `SlashCommandIngress` adapter; the welcome DM is dispatched from `SubjectProvisioningService.on_guild_joined` via the `OutboundDispatcher` port (`PublishTarget.dm()`), with `bot_runner.on_guild_join` threading `guild.owner_id` through.

**Tech Stack:** Python 3.12, discord.py `app_commands`, pytest (async tests, no decorator needed — asyncio_mode is auto), uv, pre-commit (ruff, ruff-format, mypy, import-linter, unit pytest).

**Spec:** `docs/superpowers/specs/2026-07-21-ayuda-command-welcome-dm-design.md` (approved).

## Global Constraints

- **Branch:** all work happens on `feat/ayuda-command-welcome-dm` (already created; spec committed).
- **iCloud venv workaround (MANDATORY):** prefix EVERY `uv run …` and EVERY `git commit …` with `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv`. The repo sits on iCloud-synced Desktop; the in-repo `.venv` editable install corrupts intermittently (`ModuleNotFoundError: No module named 'discord_bot'` in the pytest hook). The `/private/tmp/discord_bot_venv` env already exists and is healthy.
- **Layer boundaries (enforced by import-linter, fails CI):** `domain` imports stdlib only; `application` imports `domain` + stdlib only; `adapters` import `domain` + I/O SDKs (`discord`) only — never `application`/`infrastructure`/`graph`.
- **Sole Discord writer:** never call discord.py send APIs directly; the welcome DM goes through the `OutboundDispatcher` port. Slash replies use the interaction followup (existing ephemeral pattern) — that is the established, allowed path for command replies.
- **Copy:** all user-facing text is Rioplatense Spanish (voseo: "Mencioná", "enviá", "usá"). Reuse existing terminology: materia, cátedra, seguimiento, memoria/historial, feedback anónimo. Never invent new terms.
- **`/ayuda` reply length:** each variant ≤ 2000 chars (interaction followups do NOT auto-split; only `OutboundDispatcher` splits).
- **Commit messages:** sentence-case imperative with trailing period (repo style, no conventional-commit prefixes).
- **Slash registration:** commands are registered ONLY via `register_*` methods on `SlashCommandIngress` — no per-command gateway files (CONTEXT.md rule).

---

### Task 1: Domain help copy (`help_content.py`)

**Files:**
- Create: `src/discord_bot/domain/help_content.py`
- Test: `tests/unit/domain/test_help_content.py`

**Interfaces:**
- Consumes: nothing (pure stdlib module).
- Produces: `ayuda_reply(*, is_staff: bool, student_channel_id: str | None) -> str` and `welcome_dm_body(*, guild_name: str, student_channel_id: str | None, teacher_material_channel_id: str | None) -> str`. Task 2 imports `ayuda_reply`; Task 3 imports `welcome_dm_body`. The staff section is marked by the literal heading `**Comandos para docentes**` (tests in Tasks 1–2 assert on it).

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/domain/test_help_content.py`:

```python
"""Behavior tests for the shared /ayuda and welcome-DM copy."""

from __future__ import annotations

from discord_bot.domain.help_content import ayuda_reply, welcome_dm_body

DISCORD_MESSAGE_LIMIT = 2000


def test_student_reply_explains_bot_without_teacher_section() -> None:
    reply = ayuda_reply(is_staff=False, student_channel_id="111")

    assert "Cómo funciona el bot" in reply
    assert "<#111>" in reply
    assert "/feedback" in reply
    assert "/mi-historial" in reply
    assert "/seguimiento-activar" in reply
    assert "Comandos para docentes" not in reply


def test_staff_reply_appends_teacher_commands() -> None:
    reply = ayuda_reply(is_staff=True, student_channel_id="111")

    assert "Comandos para docentes" in reply
    assert "/actualizar-catedra" in reply
    assert "/incorporar-material" in reply
    assert "/digest-feedback" in reply


def test_reply_falls_back_to_plain_channel_name() -> None:
    reply = ayuda_reply(is_staff=False, student_channel_id=None)

    assert "#bot-estudiantes" in reply
    assert "<#" not in reply


def test_both_reply_variants_fit_one_discord_message() -> None:
    for is_staff in (False, True):
        reply = ayuda_reply(is_staff=is_staff, student_channel_id="1234567890123456789")
        assert len(reply) <= DISCORD_MESSAGE_LIMIT


def test_welcome_dm_names_guild_next_steps_and_ayuda() -> None:
    body = welcome_dm_body(
        guild_name="Sistemas Multiagente",
        student_channel_id="111",
        teacher_material_channel_id="222",
    )

    assert "Sistemas Multiagente" in body
    assert "<#111>" in body
    assert "<#222>" in body
    assert "/actualizar-catedra" in body
    assert "/incorporar-material" in body
    assert "/ayuda" in body


def test_welcome_dm_falls_back_to_plain_channel_names() -> None:
    body = welcome_dm_body(
        guild_name="Math",
        student_channel_id=None,
        teacher_material_channel_id=None,
    )

    assert "#bot-estudiantes" in body
    assert "#bot-material-docente" in body
    assert "<#" not in body
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/domain/test_help_content.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'discord_bot.domain.help_content'`

- [ ] **Step 3: Write the implementation**

Create `src/discord_bot/domain/help_content.py`:

```python
"""User-facing help copy shared by /ayuda and the guild-owner welcome DM.

Pure domain module: string constants and composition only — no I/O, no SDK
imports. The fallback channel names mirror the provisioning constants in
``adapters/discord/guild_provisioning.py`` (domain cannot import adapters, and
those names are fixed by provisioning).
"""

from __future__ import annotations

_STUDENT_CHANNEL_FALLBACK_NAME = "bot-estudiantes"
_TEACHER_MATERIAL_CHANNEL_FALLBACK_NAME = "bot-material-docente"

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
    student_channel = _channel_ref(
        student_channel_id, fallback_name=_STUDENT_CHANNEL_FALLBACK_NAME
    )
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
    student_channel = _channel_ref(
        student_channel_id, fallback_name=_STUDENT_CHANNEL_FALLBACK_NAME
    )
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/domain/test_help_content.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add src/discord_bot/domain/help_content.py tests/unit/domain/test_help_content.py
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv git commit -m "Add shared help copy for /ayuda and the owner welcome DM."
```

---

### Task 2: `/ayuda` command in `SlashCommandIngress`

**Files:**
- Modify: `src/discord_bot/adapters/discord/slash_command_ingress.py` (constants block ~line 92; `register_guild_commands` at lines 260–265; new methods after `register_memory_commands`, which ends at line 489)
- Test: `tests/unit/adapters/discord/test_help_command_gateway.py` (create)

**Interfaces:**
- Consumes: `ayuda_reply(*, is_staff: bool, student_channel_id: str | None) -> str` from Task 1; existing helpers `_guild_id`, `_run_ephemeral`, `_interaction_role_ids`, `subject_for_guild_or_none`; `SubjectRegistry.registration_for_subject(subject_id) -> SubjectRegistration | None`.
- Produces: `SlashCommandIngress.handle_ayuda(*, guild_id: str | None, role_ids: tuple[str, ...]) -> str`, `SlashCommandIngress.register_help_command(tree: app_commands.CommandTree) -> None`, and module constant `AYUDA_UNREGISTERED_REPLY: str`. `register_guild_commands` now also registers `/ayuda`. No constructor changes — existing collaborators suffice, so `main.py` and `tests/fakes/slash_command_ingress.py` are untouched.

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/adapters/discord/test_help_command_gateway.py`:

```python
"""Behavior tests for the /ayuda help command."""

from __future__ import annotations

import discord
from discord import app_commands

from discord_bot.adapters.discord.slash_command_ingress import (
    AYUDA_UNREGISTERED_REPLY,
    SlashCommandIngress,
)
from discord_bot.domain.models import GuildId, SubjectId
from tests.fakes.slash_command_ingress import make_slash_command_ingress
from tests.fakes.subject_registry import make_subject_registry

GUILD = GuildId("guild-1")
SUBJECT = SubjectId("math")


def _ingress() -> SlashCommandIngress:
    registry = make_subject_registry(guild_to_subject={GUILD: SUBJECT})
    return make_slash_command_ingress(subject_registry=registry)


async def test_student_gets_general_help_without_teacher_section() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(
        guild_id=str(GUILD), role_ids=("math-student-role",)
    )

    assert "Cómo funciona el bot" in reply
    assert "<#math-student-public>" in reply
    assert "Comandos para docentes" not in reply


async def test_teacher_role_appends_teacher_commands() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(
        guild_id=str(GUILD), role_ids=("math-teacher-role",)
    )

    assert "Comandos para docentes" in reply
    assert "/actualizar-catedra" in reply


async def test_assistant_role_appends_teacher_commands() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(
        guild_id=str(GUILD), role_ids=("math-assistant-role",)
    )

    assert "Comandos para docentes" in reply


async def test_unregistered_guild_returns_unregistered_reply() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(guild_id="guild-desconocido", role_ids=())

    assert reply == AYUDA_UNREGISTERED_REPLY


async def test_missing_guild_returns_unregistered_reply() -> None:
    ingress = _ingress()

    reply = await ingress.handle_ayuda(guild_id=None, role_ids=())

    assert reply == AYUDA_UNREGISTERED_REPLY


def test_register_help_command_adds_ayuda() -> None:
    client = discord.Client(intents=discord.Intents.default())
    tree = app_commands.CommandTree(client)
    ingress = _ingress()

    ingress.register_help_command(tree)

    names = {command.name for command in tree.get_commands()}
    assert names == {"ayuda"}
```

Notes for the implementer: `make_subject_registration` (used by `make_subject_registry`) derives ids from the subject slug — for `SubjectId("math")` the student public channel id is `"math-student-public"`, the teacher role id `"math-teacher-role"`, the assistant role id `"math-assistant-role"` (see `tests/fakes/subject_registry.py:26-43`). Async tests need no decorator (asyncio_mode is auto).

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/adapters/discord/test_help_command_gateway.py -v`
Expected: FAIL — `ImportError: cannot import name 'AYUDA_UNREGISTERED_REPLY'`

- [ ] **Step 3: Implement the command**

In `src/discord_bot/adapters/discord/slash_command_ingress.py`:

3a. Add to the imports (after the existing `from discord_bot.domain.crisis import …` block, alongside the other `discord_bot.domain` imports):

```python
from discord_bot.domain.help_content import ayuda_reply
```

3b. Add the constant next to the other reply constants (after `TEACHER_ATTACHMENT_HELP`, ~line 92):

```python
AYUDA_UNREGISTERED_REPLY = (
    "Este servidor no está registrado para ninguna materia; todavía no puedo "
    "mostrarte la guía de uso."
)
```

3c. Add `handle_ayuda` after `handle_feedback` (ends line 258):

```python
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
```

3d. Add `register_help_command` after `register_memory_commands` (ends line 489):

```python
    def register_help_command(self, tree: app_commands.CommandTree) -> None:
        ingress = self

        @app_commands.command(
            name="ayuda",
            description="Ver cómo funciona el bot y qué comandos tenés disponibles",
        )
        @app_commands.default_permissions(STUDENT_SLASH_COMMAND_PERMISSIONS)
        async def ayuda(interaction: discord.Interaction) -> None:
            await _run_ephemeral(
                interaction,
                lambda: ingress.handle_ayuda(
                    guild_id=_guild_id(interaction),
                    role_ids=_interaction_role_ids(interaction),
                ),
            )

        tree.add_command(ayuda)
```

3e. Register it in `register_guild_commands` (lines 260–265):

```python
    def register_guild_commands(self, tree: app_commands.CommandTree) -> None:
        """Register guild-scoped slash commands (teacher + student)."""
        self.register_teacher_commands(tree)
        self.register_follow_up_commands(tree)
        self.register_feedback_commands(tree)
        self.register_memory_commands(tree)
        self.register_help_command(tree)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/adapters/discord/test_help_command_gateway.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add src/discord_bot/adapters/discord/slash_command_ingress.py tests/unit/adapters/discord/test_help_command_gateway.py
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv git commit -m "Add role-adaptive /ayuda slash command."
```

---

### Task 3: Welcome DM in `SubjectProvisioningService`

**Files:**
- Modify: `src/discord_bot/application/subject_provisioning.py` (imports at lines 19–32; `on_guild_joined` at lines 76–91)
- Test: `tests/unit/application/test_subject_provisioning.py` (add tests; existing tests keep passing unchanged — the new parameter defaults to `None`)

**Interfaces:**
- Consumes: `welcome_dm_body(*, guild_name: str, student_channel_id: str | None, teacher_material_channel_id: str | None) -> str` from Task 1; existing `provision_guild`, `OutboundDispatcher.dispatch`, `PublishTarget.dm()`, `OutboundDispatchDelivered`.
- Produces: `on_guild_joined(self, guild_id: str, owner_user_id: str | None = None) -> None` — Task 4's `bot_runner` calls it with two positional args. `sync_guild_surfaces` is untouched.

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/application/test_subject_provisioning.py`. First extend two existing imports at the top of the file:

```python
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
```

Then append the new tests at the end of the test section (before the `_infrastructure` helper):

```python
async def test_on_guild_joined_dms_owner_after_fresh_provisioning() -> None:
    dispatcher = FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            _infrastructure(guild_name="Sistemas Multiagente")
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    publish = dispatcher.publishes[0]
    assert publish.publish_target == PublishTarget.dm()
    assert publish.user_id == UserId("owner-9")
    assert "Sistemas Multiagente" in publish.body
    assert "/ayuda" in publish.body


async def test_on_guild_joined_dms_owner_when_registration_already_exists() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].publish_target == PublishTarget.dm()
    assert str(registration.display_name) in dispatcher.publishes[0].body


async def test_on_guild_joined_without_owner_skips_welcome_dm() -> None:
    dispatcher = FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1")

    assert dispatcher.publishes == []


async def test_blocked_provisioning_sends_setup_note_not_welcome_dm() -> None:
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=InMemorySubjectRegistry(),
        subject_registration_writer=InMemorySubjectRegistry(),
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(
                guild_id=GuildId("123"),
                reason="missing_permissions",
                setup_channel_id="10",
            )
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("123", "owner-9")

    assert len(dispatcher.publishes) == 1
    assert dispatcher.publishes[0].publish_target.channel_id == "10"


async def test_welcome_dm_failure_does_not_raise() -> None:
    dispatcher = FakeOutboundDispatcher(fail_reason="dm_blocked_or_forbidden")
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1


async def test_sync_guild_surfaces_never_dispatches() -> None:
    dispatcher = FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.sync_guild_surfaces("guild-1")

    assert dispatcher.publishes == []
```

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/application/test_subject_provisioning.py -v`
Expected: the four DM-related tests FAIL (`on_guild_joined() takes 2 positional arguments but 3 were given` / empty `publishes`); `test_blocked_provisioning_sends_setup_note_not_welcome_dm` fails the same way; `test_sync_guild_surfaces_never_dispatches` may already pass. All pre-existing tests still pass.

- [ ] **Step 3: Implement the welcome DM**

In `src/discord_bot/application/subject_provisioning.py`:

3a. Extend imports: add `welcome_dm_body` and `OutboundDispatchDelivered`:

```python
from discord_bot.domain.help_content import welcome_dm_body
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
```

3b. Replace `on_guild_joined` (lines 76–91) with:

```python
    async def on_guild_joined(self, guild_id: str, owner_user_id: str | None = None) -> None:
        """Provision on join; DM the owner on success, post a setup note when blocked."""
        result = await self.provision_guild(guild_id=GuildId(guild_id))
        if isinstance(result, GuildProvisioningBlocked):
            if result.setup_channel_id is None:
                return
            await self.outbound_dispatcher.dispatch(
                OutboundDispatchRequest(
                    body=result.body,
                    assistance_mode=AssistanceMode.NORMAL,
                    publish_target=PublishTarget.channel(str(result.setup_channel_id)),
                    subject_id=None,
                    user_id=UserId("guild-setup"),
                )
            )
            return
        await self._dispatch_owner_welcome(
            registration=result.registration,
            owner_user_id=owner_user_id,
        )

    async def _dispatch_owner_welcome(
        self,
        *,
        registration: SubjectRegistration,
        owner_user_id: str | None,
    ) -> None:
        if owner_user_id is None:
            LOGGER.warning(
                "guild %s joined without an owner id; skipping welcome DM",
                registration.guild_id,
            )
            return
        result = await self.outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=welcome_dm_body(
                    guild_name=str(registration.display_name),
                    student_channel_id=str(registration.student_public_channel_id),
                    teacher_material_channel_id=str(registration.teacher_material_channel_id),
                ),
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.dm(),
                subject_id=registration.subject_id,
                user_id=UserId(owner_user_id),
            )
        )
        if not isinstance(result, OutboundDispatchDelivered):
            LOGGER.warning(
                "welcome DM to guild owner failed for subject %s",
                registration.subject_id,
            )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/application/test_subject_provisioning.py -v`
Expected: all passed (13 = 7 pre-existing + 6 new)

- [ ] **Step 5: Commit**

```bash
git add src/discord_bot/application/subject_provisioning.py tests/unit/application/test_subject_provisioning.py
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv git commit -m "Send an onboarding welcome DM to the guild owner after provisioning."
```

---

### Task 4: Thread `guild.owner_id` through `bot_runner`

**Files:**
- Modify: `src/discord_bot/adapters/discord/bot_runner.py` (`GuildJoinHandler` type at line 27; `on_guild_join` at lines 202–209)
- Test: `tests/unit/adapters/discord/test_bot_runner_guild_join.py` (update fakes + assertions)

**Interfaces:**
- Consumes: `on_guild_joined(guild_id: str, owner_user_id: str | None = None)` from Task 3 (already wired in `main.py:458` as a bound-method reference — the new signature flows through with **no `main.py` change**; mypy verifies).
- Produces: `GuildJoinHandler = Callable[[str, str | None], Awaitable[None]]`; `on_guild_join` passes `str(guild.owner_id)` (or `None`).

- [ ] **Step 1: Update the tests to the new contract (failing first)**

In `tests/unit/adapters/discord/test_bot_runner_guild_join.py`, replace the fakes at the bottom (lines 70–87) with:

```python
class RecordingGuildJoinHandler:
    def __init__(self) -> None:
        self.guild_ids: list[str] = []
        self.owner_ids: list[str | None] = []

    async def __call__(self, guild_id: str, owner_user_id: str | None = None) -> None:
        self.guild_ids.append(guild_id)
        self.owner_ids.append(owner_user_id)


class FailingGuildJoinHandler:
    async def __call__(self, guild_id: str, owner_user_id: str | None = None) -> None:
        del guild_id, owner_user_id
        raise RuntimeError("boom")


class FakeGuild:
    def __init__(self, guild_id: str, owner_id: str | None = None) -> None:
        self.id = guild_id
        self.owner_id = owner_id
```

(The default `owner_user_id=None` keeps `RecordingGuildJoinHandler` usable as the one-arg `guild_surface_sync_handler` in the `on_ready` tests.)

Update `test_on_guild_join_invokes_configured_handler` (lines 12–21) to:

```python
async def test_on_guild_join_invokes_configured_handler() -> None:
    handler = RecordingGuildJoinHandler()
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        guild_join_handler=handler,
    )

    await client.on_guild_join(FakeGuild("123", owner_id="42"))

    assert handler.guild_ids == ["123"]
    assert handler.owner_ids == ["42"]
```

And add after it:

```python
async def test_on_guild_join_without_owner_passes_none() -> None:
    handler = RecordingGuildJoinHandler()
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        guild_join_handler=handler,
    )

    await client.on_guild_join(FakeGuild("123"))

    assert handler.owner_ids == [None]
```

- [ ] **Step 2: Run tests to verify the updated ones fail**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/adapters/discord/test_bot_runner_guild_join.py -v`
Expected: `test_on_guild_join_invokes_configured_handler` and `test_on_guild_join_without_owner_passes_none` FAIL (`owner_ids == [None]` vs `["42"]` / handler called with one arg); the on_ready tests still pass.

- [ ] **Step 3: Implement the threading**

In `src/discord_bot/adapters/discord/bot_runner.py`:

3a. Change line 27:

```python
GuildJoinHandler = Callable[[str, str | None], Awaitable[None]]
```

3b. Replace `on_guild_join` (lines 202–209) with:

```python
    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Provision subject infrastructure when the bot joins a guild."""
        if self.guild_join_handler is None:
            return
        owner_user_id = str(guild.owner_id) if guild.owner_id is not None else None
        try:
            await self.guild_join_handler(str(guild.id), owner_user_id)
        except Exception:
            LOGGER.exception("guild join provisioning failed for guild %s", guild.id)
```

- [ ] **Step 4: Run tests and the type/boundary checks**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/adapters/discord/test_bot_runner_guild_join.py -v`
Expected: 6 passed

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run mypy`
Expected: no errors (confirms `main.py:458` wiring matches the new `GuildJoinHandler` without edits)

- [ ] **Step 5: Commit**

```bash
git add src/discord_bot/adapters/discord/bot_runner.py tests/unit/adapters/discord/test_bot_runner_guild_join.py
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv git commit -m "Pass the guild owner id through the guild-join handler."
```

---

### Task 5: Documentation updates (drift fix + new surfaces)

**Files:**
- Modify: `docs/architecture.md` (Student controls list, lines 75–83)
- Modify: `README.md` ("Automatic provisioning" paragraph, line 64)

**Interfaces:**
- Consumes: final command names from Tasks 1–4 (`/ayuda`, `/seguimiento-activar`, `/seguimiento-desactivar`).
- Produces: docs consistent with code (no `/activar-dm`, no two-word `/seguimiento` forms).

- [ ] **Step 1: Fix `docs/architecture.md` Student controls (lines 75–83)**

Replace:

```markdown
Student controls:

- `/mi-historial`
- `/borrar-historial`
- `/restablecer-perfil`
- `/seguimiento activar`
- `/seguimiento desactivar`
- `/activar-dm`
```

with:

```markdown
Student controls:

- `/ayuda` (usage guide; staff additionally see the teacher commands)
- `/mi-historial`
- `/borrar-historial`
- `/restablecer-perfil`
- `/seguimiento-activar`
- `/seguimiento-desactivar`
```

(keep the existing `/cambiar-materia` bullet unchanged).

- [ ] **Step 2: Mention the welcome DM and `/ayuda` in `README.md`**

At the end of the **Automatic provisioning (recommended)** paragraph (line 64), append:

```markdown
After provisioning, the bot DMs the **server owner** a welcome message with next steps, and `/ayuda` shows the usage guide inside the server (staff see the teacher commands too).
```

- [ ] **Step 3: Commit**

```bash
git add docs/architecture.md README.md
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv git commit -m "Document /ayuda and the owner welcome DM; fix student-controls command drift."
```

---

### Task 6: Full gate, push, and PR

**Files:** none (verification + shipping).

- [ ] **Step 1: Run the full local gate**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pre-commit run --all-files`
Expected: all 5 hooks pass (ruff check, ruff format check, mypy, import-linter, pytest unit)

- [ ] **Step 2: Run the whole unit suite explicitly**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest -m "not integration"`
Expected: all passed, no failures

- [ ] **Step 3: Push and open the PR (ASK THE USER FIRST — outward-facing)**

```bash
git push -u origin feat/ayuda-command-welcome-dm
gh pr create --title "Add /ayuda slash command and guild-owner welcome DM" --body "$(cat <<'EOF'
## Summary
- Add a guild-scoped, role-adaptive `/ayuda` slash command: everyone sees how the bot works plus the student commands; teacher/assistant roles additionally see the teacher commands.
- DM the guild owner an onboarding welcome (channels/roles created, next steps, usage overview) after successful provisioning on guild join; skipped when blocked, on startup re-syncs, or when the owner id is unavailable, and DM failures degrade to a log warning.
- Shared Spanish copy lives in the new pure `domain/help_content.py`; docs drift fixed (`/seguimiento-activar` naming, removed nonexistent `/activar-dm`).

## Invariants
- Sole writer respected: the welcome DM goes through `OutboundDispatcher` (`PublishTarget.dm()`); `/ayuda` replies use the standard ephemeral followup path.
- Fixed non-LLM copy only — no grading, no complete solutions, no DM-origin content involved; subject isolation unaffected.

## Test plan
- [x] `uv run pytest tests/unit/domain/test_help_content.py tests/unit/adapters/discord/test_help_command_gateway.py tests/unit/application/test_subject_provisioning.py tests/unit/adapters/discord/test_bot_runner_guild_join.py -v`
- [x] Pre-commit gate (ruff, mypy, import-linter, unit pytest)
- [ ] Manual: invite the bot to a test guild → owner receives the welcome DM
- [ ] Manual: run `/ayuda` as a student (no teacher section) and as a `Docente` (teacher section present)
- [ ] Manual: run `/ayuda` in an unregistered guild → unregistered reply

🤖 Generated with [Claude Code](https://claude.com/claude-code)

> **Amendment (post final review, human-approved):** `/ayuda` carries no `@app_commands.default_permissions` marker — the student marker (`pin_messages`) would hide the command from non-admin staff roles, which deliberately lack that bit. Visible to all members; content adapts by role in `handle_ayuda`.
EOF
)"
```

Expected: PR created against `main`; CI job "Lint, type-check, unit tests" goes green; squash-merge is the human maintainer's call.

**Optional (repo pipeline):** if the maintainer wants the tracker to reflect this work, file the issue first and reference it from the PR body (`Closes #NNN`):

```bash
gh issue create --title "Add /ayuda slash command and guild-owner welcome DM" --body "$(cat <<'EOF'
## What to build
A guild-scoped `/ayuda` slash command that explains how the bot works (role-adaptive: staff also see teacher commands), and an onboarding welcome DM sent to the guild owner when the bot joins a server. Shared Spanish copy in `domain/help_content.py`. Spec: docs/superpowers/specs/2026-07-21-ayuda-command-welcome-dm-design.md.

## Acceptance criteria
- [ ] `/ayuda` is registered as a guild command, replies ephemerally, and fits one Discord message.
- [ ] Students see the general guide + student commands; teacher/assistant roles additionally see the teacher commands.
- [ ] Unregistered guilds get a Spanish short-circuit reply.
- [ ] On guild join with successful provisioning (fresh or existing), the owner receives a welcome DM via OutboundDispatcher; blocked provisioning and startup re-syncs never DM; DM failure degrades to a log warning.
- [ ] docs/architecture.md student-controls drift fixed (`/seguimiento-activar`, no `/activar-dm`).
- [ ] Formatting, lint, typing, import-boundary checks, and non-integration tests pass.
EOF
)" --label enhancement --label adapter
```
