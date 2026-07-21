# Design: `/ayuda` slash command + guild-owner welcome DM

**Date:** 2026-07-21
**Status:** Approved 2026-07-21

## Goal

Two user-facing additions, one vertical slice:

1. A guild-scoped `/ayuda` slash command that explains how the bot works, adapting its content to the invoker (students see general + student commands; staff additionally see teacher commands).
2. A welcome DM sent to the **guild owner** when the bot is invited to a server, containing owner-focused onboarding (what was provisioned, next steps) plus the same how-the-bot-works overview.

## Decisions made during brainstorming

| Question | Decision |
| --- | --- |
| DM recipient on invite | Guild owner, always (no audit-log inviter lookup) |
| `/ayuda` audience | One command, role-adaptive (staff section appended for teacher/assistant roles) |
| Command surface | Guild-only (no DM registration; can be added later) |
| Command name | `/ayuda` (consistent with the all-Spanish command set) |
| Welcome DM content | Owner onboarding + help overview (not a bare pointer, not a copy of `/ayuda`) |
| Approach | Shared copy in `domain/` (see Architecture) |

## Architecture

One slice, four small pieces. The key constraint: the welcome DM is sent from the
application layer (`SubjectProvisioningService`), and import-linter forbids
`application → adapters`, so copy shared between `/ayuda` (adapter) and the DM
(application) must live in `domain/` — precedent: `domain/fail_closed_reply.py`.

### 1. `domain/help_content.py` (new, pure)

All Spanish copy as module constants plus two pure functions:

- `ayuda_reply(*, is_staff: bool, student_channel_id: str | None) -> str`
- `welcome_dm_body(*, guild_name: str, student_channel_id: str | None, teacher_material_channel_id: str | None) -> str`

Channel ids render as real `<#id>` mentions, falling back to plain-text channel
names (`#bot-estudiantes` style) when `None`. Copy mirrors the pinned
`ChannelGuidance` phrasing in `adapters/discord/guild_provisioning.py` and reuses
established terminology (materia, cátedra, seguimiento, memoria/historial,
feedback anónimo). Rioplatense voseo, like all existing user-facing copy.

### 2. `adapters/discord/slash_command_ingress.py`

New `register_help_command` method, called from `register_guild_commands`:

- `@app_commands.command(name="ayuda", description=<Spanish>)` with **no**
  `default_permissions` marker — visible to every member (staff roles lack
  `pin_messages` by design, so the student marker would hide `/ayuda` from
  non-admin staff); content adapts by role inside the handler.
- Thin nested handler delegating to `_run_ephemeral`.
- `handle_ayuda` method: resolve subject via `subject_for_guild_or_none`
  (unregistered guild → existing Spanish short-circuit constant); detect staff by
  intersecting `_interaction_role_ids(interaction)` with the registration's
  `{teacher_role_id, assistant_role_id}`; compose the reply from
  `domain/help_content.py`.

No per-command gateway file (per `CONTEXT.md` `slash_command_ingress` rules).

### 3. `application/subject_provisioning.py`

`on_guild_joined` gains an `owner_user_id: str | None` parameter. After
`provision_guild` returns `SubjectProvisioningCreated` or
`SubjectProvisioningAlreadyExists`, dispatch the welcome DM:

```python
OutboundDispatchRequest(
    body=welcome_dm_body(...),
    assistance_mode=AssistanceMode.NORMAL,
    publish_target=PublishTarget.dm(),
    subject_id=registration.subject_id,
    user_id=UserId(owner_user_id),
)
```

Same pattern as the existing blocked-setup note in this service. The
`welcome_dm_body` inputs come from the returned registration (`display_name`,
`student_public_channel_id`, `teacher_material_channel_id`), available on both
`Created` and `AlreadyExists`.
`sync_guild_surfaces` (startup re-sync path) is untouched — no DM spam on restarts.

### 4. `adapters/discord/bot_runner.py` + `main.py`

`on_guild_join` passes `str(guild.owner_id)` through the updated
`guild_join_handler` callable type (in `StudentClientDeps`). `main.py` wiring
follows the changed signature. No other changes.

## Data flow

- **/ayuda**: interaction → defer ephemeral → guild→subject lookup → role check →
  compose from `help_content` → ephemeral followup. No LLM, no OutputPolicy
  (fixed non-LLM copy, same as every existing slash-command reply).
- **Welcome DM**: `on_guild_join(guild)` → `on_guild_joined(guild_id, owner_id)` →
  idempotent provisioning → on success, dispatcher DM to owner. The dispatcher
  already handles user resolution by snowflake, 2000-char splitting, and retry.
  Re-invite (kick + re-add) re-sends the DM — intentional.

## Content outline

- **/ayuda — everyone:** what the bot is (tutor + admin Q&A for this materia);
  where to use it (@mention in the student channel, answers are public; DMs for
  private follow-up); what it never does (no grading/official correction, no
  complete ready-to-submit solutions); verification flow (institutional email in
  #verificaciones); student commands: `/feedback`, `/mi-historial`,
  `/borrar-historial`, `/restablecer-perfil`, `/seguimiento-activar`,
  `/seguimiento-desactivar`, plus a note that `/cambiar-materia` exists in DMs.
- **/ayuda — staff extra section:** `/actualizar-catedra`, `/incorporar-material`,
  `/digest-feedback` + pointer to the material channel.
- **Welcome DM:** "acabo de configurar tu servidor" — channels/roles created;
  next steps (student verification flow, publish cátedra via
  `/actualizar-catedra`, index material via `/incorporar-material`); the same
  how-it-works overview; pointer to `/ayuda` in the server.
- Each `/ayuda` variant stays **≤ 2000 chars** (interaction followups don't
  auto-split) — enforced by a unit test.

## Error handling

- `guild.owner_id is None` → skip DM, log warning.
- Owner has DMs blocked → dispatcher returns `Failed("dm_blocked_or_forbidden")`
  → log warning, never raise (provisioning already succeeded; matches existing
  degrade discipline).
- Provisioning blocked → existing setup-channel note only; **no DM** (the
  channels the copy references may not exist).

## Testing

- **Domain:** content functions — staff section present/absent, channel-mention
  fallback, ≤ 2000-char guard on both `/ayuda` variants.
- **Adapter:** `handle_ayuda` unit tests with fakes via
  `make_slash_command_ingress` (staff vs student vs unregistered guild); extend
  the existing CommandTree registration name-set test with `ayuda`.
- **Application:** fake dispatcher — DM sent on `Created` and `AlreadyExists`,
  not on `Blocked`, not from `sync_guild_surfaces`; `None` owner skips; dispatch
  failure doesn't raise.

## Docs to update

- `docs/architecture.md` student-controls list: fix existing drift
  (`/seguimiento activar` → `/seguimiento-activar`, drop nonexistent
  `/activar-dm`) and add `/ayuda`.
- README server-layout section + onboarding docs: mention `/ayuda` and the
  owner welcome DM.

## Process (per repo conventions)

1. File a vertical-slice issue: `## What to build`, `## Acceptance criteria`
   (checkboxes, ending with the standard gate item), label `enhancement` +
   `adapter`.
2. Branch `feat/ayuda-command-welcome-dm`.
3. PR: `## Summary` + `## Test plan` (pytest commands, pre-commit gate,
   manual Discord QA items) + invariant call-outs (sole-writer
   OutboundDispatcher, subject isolation, no DM-origin leaks).
4. Squash-merge after the 5-check gate (ruff, format, mypy, import-linter,
   unit pytest).

## Out of scope

- DM-surface `/ayuda` registration (ADR-0005 global sync path) — future work.
- Audit-log inviter lookup.
- DM fallback to a channel when the owner's DMs are closed.
- Sharing/refactoring the pinned `ChannelGuidance` constants themselves.
