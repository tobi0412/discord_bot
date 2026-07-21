# Re-invite Blocked-Resync Owner Note (#194) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When the bot rejoins a guild and the surface re-sync is blocked (orphaned overwrites / role hierarchy), append an actionable Spanish warning to the owner welcome DM instead of only logging.

**Architecture:** Thread the gateway's blocked reason through `SubjectProvisioningAlreadyExists` (new defaulted field), compose the warning as a pure function in `domain/help_content.py` (reason-branching copy with `<#id>` channel mentions), and append it to the welcome DM body in `SubjectProvisioningService`. README gains a recovery subsection.

**Tech Stack:** Python 3.12, pytest (asyncio_mode auto), uv, pre-commit (ruff, ruff-format, mypy, import-linter, unit pytest).

**Spec:** `docs/superpowers/specs/2026-07-21-reinvite-blocked-resync-note-design.md` (approved). Closes #194.

## Global Constraints

- **Branch:** all work on `fix/reinvite-blocked-resync-note` (already created; spec committed).
- **iCloud venv workaround (MANDATORY):** prefix EVERY `uv run …` and EVERY `git commit …` with `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv`.
- **Layer boundaries (import-linter):** `domain` = stdlib only; `application` = `domain` + stdlib only.
- **Copy:** Rioplatense Spanish (voseo). Reuse `_channel_ref` and the fallback-name pattern already in `help_content.py`.
- **Behavior invariants:** `sync_guild_surfaces` stays silent; fresh-blocked provisioning keeps its existing setup-channel note; `welcome_dm_body`'s signature is untouched; DM failures never raise.
- **Commit messages:** sentence-case imperative with trailing period.

---

### Task 1: Domain — blocked-reason field + warning copy

**Files:**
- Modify: `src/discord_bot/domain/subject.py:77-81` (`SubjectProvisioningAlreadyExists`)
- Modify: `src/discord_bot/domain/help_content.py` (add two fallback constants + `resync_blocked_section`)
- Test: `tests/unit/domain/test_help_content.py` (append)

**Interfaces:**
- Consumes: existing `_channel_ref(channel_id: str | None, *, fallback_name: str) -> str` in `help_content.py`.
- Produces (Task 2 depends on both):
  - `SubjectProvisioningAlreadyExists(registration=..., resync_blocked_reason: str | None = None)` — new defaulted field.
  - `resync_blocked_section(reason: str, *, teacher_material_channel_id: str | None, teacher_digest_channel_id: str | None, teacher_crisis_channel_id: str | None) -> str` — the warning copy; contains the literal `**Atención` heading.

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/domain/test_help_content.py` (the file already imports from `discord_bot.domain.help_content`; extend that import):

```python
from discord_bot.domain.help_content import (
    ayuda_reply,
    resync_blocked_section,
    welcome_dm_body,
)
```

New tests at the end of the file:

```python
def test_resync_section_role_hierarchy_asks_to_raise_the_bot_role() -> None:
    section = resync_blocked_section(
        "role_hierarchy",
        teacher_material_channel_id="1",
        teacher_digest_channel_id="2",
        teacher_crisis_channel_id="3",
    )

    assert "Atención" in section
    assert "Estudiante" in section
    assert "Docente" in section
    assert "Ayudante" in section
    assert "<#" not in section


def test_resync_section_channel_access_names_the_teacher_channels() -> None:
    section = resync_blocked_section(
        "channel_inaccessible",
        teacher_material_channel_id="1",
        teacher_digest_channel_id="2",
        teacher_crisis_channel_id="3",
    )

    assert "Atención" in section
    assert "Ver canal" in section
    assert "<#1>, <#2> y <#3>" in section


def test_resync_section_falls_back_to_plain_channel_names() -> None:
    section = resync_blocked_section(
        "missing_permissions",
        teacher_material_channel_id=None,
        teacher_digest_channel_id=None,
        teacher_crisis_channel_id=None,
    )

    assert "#bot-material-docente" in section
    assert "#bot-feedback-docente" in section
    assert "#bot-crisis-docente" in section
    assert "<#" not in section
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/domain/test_help_content.py -v`
Expected: FAIL — `ImportError: cannot import name 'resync_blocked_section'`

- [ ] **Step 3: Implement**

3a. In `src/discord_bot/domain/subject.py`, replace `SubjectProvisioningAlreadyExists` (lines 77–81) with:

```python
@dataclass(frozen=True, slots=True)
class SubjectProvisioningAlreadyExists:
    """The guild already had a persisted subject registration.

    ``resync_blocked_reason`` carries the gateway's blocked reason when the
    Discord surface re-sync could not complete (e.g. after a kick +
    re-invite orphaned the channel overwrites); ``None`` when healthy.
    """

    registration: SubjectRegistration
    resync_blocked_reason: str | None = None
```

3b. In `src/discord_bot/domain/help_content.py`, add below `_TEACHER_MATERIAL_CHANNEL_FALLBACK_NAME`:

```python
_TEACHER_DIGEST_CHANNEL_FALLBACK_NAME = "bot-feedback-docente"
_TEACHER_CRISIS_CHANNEL_FALLBACK_NAME = "bot-crisis-docente"
```

and add at the end of the module:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/domain/test_help_content.py tests/unit/application/test_subject_provisioning.py -v`
Expected: all pass (the new field is defaulted, so existing `SubjectProvisioningAlreadyExists(registration=...)` constructions and equality assertions keep working)

- [ ] **Step 5: Commit**

```bash
git add src/discord_bot/domain/subject.py src/discord_bot/domain/help_content.py tests/unit/domain/test_help_content.py
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv git commit -m "Add blocked-resync reason field and owner warning copy."
```

---

### Task 2: Application — record the reason, append the DM section

**Files:**
- Modify: `src/discord_bot/application/subject_provisioning.py` (imports; `provision_guild` lines 54–76; `on_guild_joined` lines 78–97; `_dispatch_owner_welcome` lines 99–128)
- Test: `tests/unit/application/test_subject_provisioning.py` (append)

**Interfaces:**
- Consumes from Task 1: `SubjectProvisioningAlreadyExists.resync_blocked_reason: str | None`; `resync_blocked_section(reason, *, teacher_material_channel_id, teacher_digest_channel_id, teacher_crisis_channel_id) -> str`.
- Produces: no signature changes visible outside the module (`on_guild_joined(guild_id, owner_user_id=None)` unchanged; `sync_guild_surfaces` unchanged).

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/application/test_subject_provisioning.py`:

```python
async def test_blocked_resync_reason_is_recorded_on_already_exists() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(guild_id=GuildId("guild-1"), reason="channel_inaccessible")
        ),
        outbound_dispatcher=FakeOutboundDispatcher(),
    )

    result = await service.provision_guild(guild_id=GuildId("guild-1"))

    assert result == SubjectProvisioningAlreadyExists(
        registration=registration,
        resync_blocked_reason="channel_inaccessible",
    )


async def test_on_guild_joined_appends_resync_warning_to_welcome_dm() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(guild_id=GuildId("guild-1"), reason="channel_inaccessible")
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    body = dispatcher.publishes[0].body
    assert "Gracias por invitarme" in body
    assert "Atención" in body
    assert "<#math-teacher-material>" in body
    assert "<#math-teacher-digest>" in body
    assert "<#math-teacher-crisis>" in body


async def test_on_guild_joined_role_hierarchy_warning_reaches_the_dm() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(guild_id=GuildId("guild-1"), reason="role_hierarchy")
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    body = dispatcher.publishes[0].body
    assert "Atención" in body
    assert "Estudiante" in body
    assert "Docente" in body
    assert "Ayudante" in body


async def test_sync_guild_surfaces_blocked_resync_stays_silent() -> None:
    registration = make_subject_registration(
        subject_id=SubjectId("math"),
        guild_id=GuildId("guild-1"),
    )
    registry = InMemorySubjectRegistry(registrations={registration.subject_id: registration})
    dispatcher = FakeOutboundDispatcher()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(
            GuildProvisioningBlocked(guild_id=GuildId("guild-1"), reason="channel_inaccessible")
        ),
        outbound_dispatcher=dispatcher,
    )

    await service.sync_guild_surfaces("guild-1")

    assert dispatcher.publishes == []


async def test_on_guild_joined_healthy_resync_omits_warning() -> None:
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
    assert "Atención" not in dispatcher.publishes[0].body


async def test_fresh_provisioning_welcome_dm_has_no_warning() -> None:
    dispatcher = FakeOutboundDispatcher()
    registry = InMemorySubjectRegistry()
    service = SubjectProvisioningService(
        subject_registry=registry,
        subject_registration_writer=registry,
        guild_provisioning_gateway=FakeGuildProvisioningGateway(_infrastructure()),
        outbound_dispatcher=dispatcher,
    )

    await service.on_guild_joined("guild-1", "owner-9")

    assert len(dispatcher.publishes) == 1
    assert "Atención" not in dispatcher.publishes[0].body
```

Note: `make_subject_registration(subject_id=SubjectId("math"), ...)` derives channel ids `math-teacher-material`, `math-teacher-digest`, `math-teacher-crisis` (see `tests/fakes/subject_registry.py:32-34`) — that is what the `<#...>` assertions rely on.

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/application/test_subject_provisioning.py -v`
Expected: `test_blocked_resync_reason_is_recorded_on_already_exists` FAILS (field is `None`); `test_on_guild_joined_appends_resync_warning_to_welcome_dm` and `test_on_guild_joined_role_hierarchy_warning_reaches_the_dm` FAIL (no "Atención" in body). `test_sync_guild_surfaces_blocked_resync_stays_silent` and the two "omits warning" tests already pass — they pin current behavior against regression. All pre-existing tests still pass.

- [ ] **Step 3: Implement**

In `src/discord_bot/application/subject_provisioning.py`:

3a. Extend the help-content import (line 11):

```python
from discord_bot.domain.help_content import resync_blocked_section, welcome_dm_body
```

3b. In `provision_guild`, replace the already-exists branch (lines 57–68) with:

```python
        if existing_subject is not None:
            registration = await self.subject_registry.registration_for_subject(existing_subject)
            if registration is not None:
                # Re-sync Discord roles/channel overwrites without rewriting subject_id.
                synced = await self.guild_provisioning_gateway.provision_guild(guild_id)
                resync_blocked_reason: str | None = None
                if isinstance(synced, GuildProvisioningBlocked):
                    resync_blocked_reason = synced.reason
                    LOGGER.warning(
                        "discord surface sync blocked for guild %s: %s",
                        guild_id,
                        synced.reason,
                    )
                return SubjectProvisioningAlreadyExists(
                    registration=registration,
                    resync_blocked_reason=resync_blocked_reason,
                )
```

3c. In `on_guild_joined`, replace the final call (lines 94–97) with:

```python
        await self._dispatch_owner_welcome(
            registration=result.registration,
            owner_user_id=owner_user_id,
            resync_blocked_reason=(
                result.resync_blocked_reason
                if isinstance(result, SubjectProvisioningAlreadyExists)
                else None
            ),
        )
```

3d. Replace `_dispatch_owner_welcome` (lines 99–128) with:

```python
    async def _dispatch_owner_welcome(
        self,
        *,
        registration: SubjectRegistration,
        owner_user_id: str | None,
        resync_blocked_reason: str | None = None,
    ) -> None:
        if owner_user_id is None:
            LOGGER.warning(
                "guild %s joined without an owner id; skipping welcome DM",
                registration.guild_id,
            )
            return
        body = welcome_dm_body(
            guild_name=str(registration.display_name),
            student_channel_id=str(registration.student_public_channel_id),
            teacher_material_channel_id=str(registration.teacher_material_channel_id),
        )
        if resync_blocked_reason is not None:
            warning = resync_blocked_section(
                resync_blocked_reason,
                teacher_material_channel_id=str(registration.teacher_material_channel_id),
                teacher_digest_channel_id=str(registration.teacher_digest_channel_id),
                teacher_crisis_channel_id=str(registration.teacher_crisis_channel_id),
            )
            body = f"{body}\n\n{warning}"
        result = await self.outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=body,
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

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/application/test_subject_provisioning.py tests/unit/domain/test_help_content.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add src/discord_bot/application/subject_provisioning.py tests/unit/application/test_subject_provisioning.py
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv git commit -m "Append blocked-resync warning to the owner welcome DM."
```

---

### Task 3: README recovery docs + gate + PR

**Files:**
- Modify: `README.md` (after the "Automatic provisioning (recommended)" paragraph)

**Interfaces:**
- Consumes: final behavior from Tasks 1–2 and #193's join-time command re-sync (documented together; #193 ships separately).

- [ ] **Step 1: Add the recovery paragraph**

In `README.md`, directly after the "**Automatic provisioning (recommended):**" paragraph, add:

```markdown
**Recovering after kick + re-invite:** kicking the bot deletes its managed role and its guild slash commands. After re-inviting: (1) drag the bot's new role above `Estudiante` / `Docente` / `Ayudante` again, and (2) grant that role **View Channel** on the locked teacher channels (`bot-material-docente`, `bot-feedback-docente`, `bot-crisis-docente`) — their permission overwrites still point at the deleted role. The bot republishes its guild slash commands automatically on the re-invite, retries the surface re-sync on every restart or re-invite, and flags any pending step in the owner welcome DM.
```

- [ ] **Step 2: Run the full gate**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pre-commit run --all-files`
Expected: all 5 hooks pass

- [ ] **Step 3: Commit**

```bash
git add README.md
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv git commit -m "Document kick and re-invite recovery in the README."
```

- [ ] **Step 4: Push and open the PR (ASK THE USER FIRST — outward-facing)**

```bash
git push -u origin fix/reinvite-blocked-resync-note
gh pr create --title "Surface blocked surface-resync in the owner welcome DM" --body "$(cat <<'EOF'
## Summary
- Thread the gateway's blocked-resync reason through `SubjectProvisioningAlreadyExists` and append an actionable Spanish warning section to the owner welcome DM: role-hierarchy problems ask to raise the bot role; channel-access problems name the three locked teacher channels as clickable mentions with the exact permission to grant.
- Startup/reconnect re-syncs stay silent **by design** (matching the existing blocked-note pattern): the join-time DM is the single in-Discord signal, so reconnect loops never spam. If the join DM is missed, the fix lives in the README recovery section. Fresh-blocked provisioning keeps its setup-channel note; `welcome_dm_body` signature unchanged.
- README documents the kick + re-invite recovery steps.

Closes #194.

## Test plan
- [x] `uv run pytest tests/unit/domain/test_help_content.py tests/unit/application/test_subject_provisioning.py -v`
- [x] Pre-commit gate (ruff, mypy, import-linter, unit pytest)
- [ ] Manual: kick + re-invite with orphaned teacher-channel overwrites → welcome DM includes the "Atención" section naming the three channels

🤖 Generated with [Claude Code](https://claude.com/claude-code)
EOF
)"
```
