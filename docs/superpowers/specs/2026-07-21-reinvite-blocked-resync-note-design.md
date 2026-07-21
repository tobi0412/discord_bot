# Design: surface blocked surface-resync in the owner welcome DM (#194)

**Date:** 2026-07-21
**Status:** Approved 2026-07-21
**Issue:** #194

## Problem

Kicking the bot deletes its managed integration role. The locked teacher
channels keep permission overwrites referencing that deleted role, so after
re-invite the bot cannot view them (`403 Missing Access` /
`channel_inaccessible`) and self-healing provisioning cannot repair overwrites
on channels it cannot see. Today the already-registered resync path swallows
the blocked result into a log warning; the admin gets no in-Discord signal.
Observed live 2026-07-21: repeated `channel_inaccessible` / `role_hierarchy`
warnings across restarts until the owner manually re-granted channel access.

## Decision

Thread the blocked-resync reason through the existing provisioning result and
append an actionable Spanish section to the owner welcome DM (the owner can
see the locked channels — only the bot can't — so `<#id>` mentions are
clickable for them). Auto-heal is impossible by design: the bot cannot edit
overwrites on channels it cannot view.

## Design

1. **`domain/subject.py`** — `SubjectProvisioningAlreadyExists` gains
   `resync_blocked_reason: str | None = None` (frozen dataclass, defaulted —
   existing constructions and equality assertions keep working).
2. **`application/subject_provisioning.py`** — `provision_guild`'s
   already-exists path keeps the log warning but now returns
   `SubjectProvisioningAlreadyExists(registration=registration,
   resync_blocked_reason=synced.reason)` when the gateway resync came back
   `GuildProvisioningBlocked` (else `None`). `on_guild_joined` passes the
   reason into `_dispatch_owner_welcome`, which appends the new copy section
   to the welcome body when the reason is set. `SubjectProvisioningCreated`
   cannot carry a reason (a blocked fresh provision returns early), and
   `sync_guild_surfaces` stays silent — startup/reconnect behavior unchanged.
3. **`domain/help_content.py`** — new pure function:

   ```python
   def resync_blocked_section(
       reason: str,
       *,
       teacher_material_channel_id: str | None,
       teacher_digest_channel_id: str | None,
       teacher_crisis_channel_id: str | None,
   ) -> str
   ```

   Rioplatense Spanish, `**Atención**`-style heading, branching on reason:
   - `role_hierarchy` → ask the admin to raise the bot's role above
     Estudiante/Docente/Ayudante (Server Settings → Roles).
   - any other reason (`channel_inaccessible`, `missing_permissions`, …) →
     ask for **Ver canal** for the bot's role on the three teacher channels,
     rendered as `<#id>` mentions with plain-name fallback (same
     `_channel_ref` helper already in the module).
   - Both branches close with: the bot re-checks on every restart and
     re-invite.
4. **`on_guild_joined` composition** — welcome body becomes
   `welcome_dm_body(...)` + `"\n\n"` + section when blocked.
   `welcome_dm_body`'s signature is untouched.
5. **README** — new short subsection under the server-layout/provisioning
   docs: "Recovering after kick + re-invite" (role position + re-granting
   View Channel on locked teacher channels; note that a re-invite also
   restores slash commands per #193).

## Error handling

Unchanged from the welcome-DM slice: owner `None` → skip + warn; DM dispatch
failure → warn, never raise; fresh-blocked keeps the existing setup-channel
note (no DM).

## Testing

- **Domain** (`tests/unit/domain/test_help_content.py`): section copy for
  `role_hierarchy` (mentions raising the role, no channel mentions) vs
  `channel_inaccessible` (three `<#id>` mentions, fallback names when ids are
  `None`).
- **Application** (`tests/unit/application/test_subject_provisioning.py`):
  - `provision_guild` already-exists + blocked gateway resync →
    `resync_blocked_reason` set; healthy resync → `None`.
  - `on_guild_joined` with blocked resync → single DM whose body contains
    both the welcome copy and the section; healthy → no section.
  - Fresh `Created` → never a section. `sync_guild_surfaces` → no dispatch.

## Out of scope

- Auto-healing inaccessible channels (impossible without seeing them).
- Notes on startup/reconnect re-syncs (stays silent by design).
- Issue #193 (command re-sync) — separate slice.

## Process

Branch `fix/reinvite-blocked-resync-note` off `main`; PR closes #194;
squash-merge after the 5-check gate.
