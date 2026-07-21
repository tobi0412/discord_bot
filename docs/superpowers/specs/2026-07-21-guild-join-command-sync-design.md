# Design: re-sync guild slash commands on guild join (#193)

**Date:** 2026-07-21
**Status:** Approved 2026-07-21
**Issue:** #193

## Problem

Discord deletes an application's guild-scoped slash commands when the bot is
kicked. Guild commands are only registered/synced in
`StudentMentionDiscordClient.setup_hook` (ADR-0005 ordering), so a kicked +
re-invited guild has zero commands until the bot process restarts. Observed
live 2026-07-21: `GET /applications/{app}/guilds/{guild}/commands` returned
`[]` after re-invite; a restart restored all 10. Brand-new guilds invited
mid-process have the same gap.

## Decision

Stash the guild command set in the client during `setup_hook`; replay it into
the joining guild's scope on `on_guild_join`. Adapter-only — no domain port,
no application change (the fix is pure Discord command-tree mechanics owned by
the client).

## Design

In `adapters/discord/bot_runner.py`:

1. **Capture.** `setup_hook` registers guild commands into the tree's global
   scope before the ADR-0005 clear. Extract that step into
   `_register_guild_command_set() -> None`, which calls
   `self.slash_command_ingress.register_guild_commands(self.tree)` and stores
   `self._guild_command_set = tuple(self.tree.get_commands())`. `__init__`
   initializes `self._guild_command_set: tuple[app_commands.Command[Any, ..., Any] | app_commands.Group | app_commands.ContextMenu, ...] = ()`.
   `setup_hook` calls the new method where it called
   `register_guild_commands` directly; everything else (per-guild
   `copy_global_to` + `sync` loop, `clear_commands(guild=None)`, DM command
   registration, global sync) is unchanged.
2. **Replay.** New method `_sync_guild_commands(guild_id: int) -> None`:
   builds `discord.Object(id=guild_id)`, adds every stashed command via
   `self.tree.add_command(command, guild=guild_obj, override=True)`, then
   `await self.tree.sync(guild=guild_obj)`. The `on_guild_join` call site
   wraps the sync in a broad `except Exception` that is logged
   (`LOGGER.exception`), never raised — consistent with the other event
   handlers (`on_message`, `on_interaction`, `on_ready`).
3. **Hook.** `on_guild_join` runs the provisioning handler first (so a
   brand-new guild is registered before commands appear), then calls
   `_sync_guild_commands(guild.id)` in its own try/except. Command sync runs
   even when the provisioning handler fails — the two concerns degrade
   independently. When `_guild_command_set` is empty (ingress absent, e.g.
   bare test client), the method returns without syncing.

ADR-0005 invariants preserved: the global scope still ends up holding only
DM commands; guild commands are only ever written to per-guild scopes.

## Error handling

- Discord API failure during join-time sync → `LOGGER.exception`, handler
  returns normally.
- Provisioning handler failure → existing containment; command sync still
  runs.
- No ingress / empty command set → no-op.

## Testing

`tests/unit/adapters/discord/test_bot_runner_guild_join.py`:

- `on_guild_join` with a stashed command set adds the commands to the joining
  guild's tree scope (`tree.get_commands(guild=discord.Object(id=...))` names
  match) and awaits `tree.sync(guild=...)` (patch `tree.sync` with an async
  recorder).
- `on_guild_join` still invokes the provisioning handler with
  `(guild_id, owner_id)` (existing tests keep passing).
- A sync failure (any exception) is contained by `on_guild_join`.
- Provisioning handler raising does not prevent the command sync.
- Empty `_guild_command_set` → `tree.sync` not called.
- `_register_guild_command_set` registers via the ingress and captures a
  non-empty tuple (use `make_slash_command_ingress`).

## Out of scope

- Re-syncing commands for other guilds on join.
- Any change to the DM-command global scope or ADR-0005 startup ordering.
- Issue #194 (blocked-resync note) — separate slice.

## Process

Branch `fix/guild-join-command-sync` off `main`; PR closes #193; squash-merge
after the 5-check gate.
