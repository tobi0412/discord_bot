# ADR-0005: Global command sync for DM-only student commands

**Status:** Accepted
**Date:** 2026-07-17
**Deciders:** Team
**Relates to:** [ADR-0004](0004-langgraph-and-tool-calling.md) §1 (DM subject binding); issue [#105](https://github.com/lgonzalezrouco/discord_bot/issues/105)

## Context

Every slash command today is **guild-synced only**: `StudentMentionDiscordClient.setup_hook`
(`adapters/discord/bot_runner.py`) loops the registered guilds doing
`tree.copy_global_to(guild)` + `tree.sync(guild=…)`, and there is **no global
`tree.sync()`**. Discord only surfaces guild-scoped commands inside that guild's
channels — they never appear in a user's DM with the bot. So the existing student
commands (`/feedback`, `/seguimiento-*`, `/mi-historial`) are guild-only in practice;
their `guild_id=None` handling is defensive, not a DM entry point.

Issue #105 adds `/cambiar-materia`, a command that configures the student's **DM**
subject binding and is intended to be invoked **from the DM** with the bot. A command
that is reachable in DMs must be **globally synced**; guild sync cannot deliver it.

## Decision

Introduce a **global command-sync path** for DM-reachable commands, alongside the
existing per-guild sync:

1. Add a global `await tree.sync()` (no `guild=`) in `setup_hook` for DM-only commands.
2. Mark such commands **DM-only** via `app_commands.allowed_contexts` (guilds excluded,
   DMs/private channels allowed) so they never surface in guild channels.
3. **Exclude DM-only commands from `copy_global_to(guild)`** so the per-guild loop does
   not also register them into every guild.

Guild-scoped commands keep their current per-guild sync unchanged. `/cambiar-materia`
is the first command to use the global path.

## Considered options

- **Guild-sync `/cambiar-materia` like its siblings.** Rejected: it would only work
  from guild channels, not the DM where a student manages their DM binding — contradicting
  the feature's intent. Zero new infra, but wrong reachability.
- **User-installable (user-context) app command.** Rejected as heavier than needed:
  changes the app's install model for one command; global sync with a dms-only context is
  the smaller, well-scoped step.

## Consequences

- Global commands propagate to Discord **up to ~1 hour** after sync (guild sync is
  near-instant) — an accepted first-use latency for DM commands.
- The bot now runs **two sync modes** (global for DM-only commands, per-guild for the
  rest); the `copy_global_to` exclusion is the subtlety that keeps DM-only commands out of
  guild channels. This ADR records why, so the mix is not "fixed" back to one mode.
