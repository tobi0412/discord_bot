# Guild-Join Slash Command Re-sync (#193) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Republish the guild slash-command set when the bot joins (or rejoins) a guild, so kick + re-invite no longer leaves the guild commandless until a process restart.

**Architecture:** Adapter-only change in `StudentMentionDiscordClient` (`bot_runner.py`): `setup_hook` stashes the guild command set it already builds before the ADR-0005 global clear; `on_guild_join` replays the stashed commands into the joining guild's tree scope and syncs — after the provisioning handler, with independent error containment.

**Tech Stack:** Python 3.12, discord.py `app_commands.CommandTree`, pytest (asyncio_mode auto, `unittest.mock.patch.object` / `AsyncMock`), uv, pre-commit (ruff, ruff-format, mypy, import-linter, unit pytest).

**Spec:** `docs/superpowers/specs/2026-07-21-guild-join-command-sync-design.md` (approved). Closes #193.

## Global Constraints

- **Branch:** all work on `fix/guild-join-command-sync` (already created; spec committed).
- **iCloud venv workaround (MANDATORY):** prefix EVERY `uv run …` and EVERY `git commit …` with `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv`.
- **ADR-0005 invariants:** the global scope ends startup holding only DM commands; guild commands are written only to per-guild scopes; the `setup_hook` ordering (register guild set → per-guild copy+sync → clear global → DM commands → global sync) is unchanged.
- **Event-handler discipline:** join-time failures are logged (`LOGGER.exception`) and contained, never raised; provisioning and command sync degrade independently.
- **Commit messages:** sentence-case imperative with trailing period.

---

### Task 1: Stash-and-replay in `bot_runner.py`

**Files:**
- Modify: `src/discord_bot/adapters/discord/bot_runner.py` (`__init__` ~line 58-84; `setup_hook` ~line 116-150; `on_guild_join` ~line 203-211)
- Test: `tests/unit/adapters/discord/test_bot_runner_guild_join.py` (append tests + one import)

**Interfaces:**
- Consumes: `SlashCommandIngress.register_guild_commands(tree)` (existing); `make_slash_command_ingress()` from `tests/fakes/slash_command_ingress.py`.
- Produces: `StudentMentionDiscordClient._register_guild_command_set() -> None` (called by `setup_hook`), `StudentMentionDiscordClient._sync_guild_commands(guild_id: int) -> None` (async; called by `on_guild_join`), attribute `_guild_command_set: tuple[...] = ()`.

- [ ] **Step 1: Write the failing tests**

In `tests/unit/adapters/discord/test_bot_runner_guild_join.py`:

1a. Replace the import block at the top of the file with this exact, ruff-isort-sorted block (`tests.*` is first-party alongside `discord_bot.*` per pyproject's `src = ["src", "tests"]` — an unsorted block fails the `ruff check` hook with I001):

```python
from unittest.mock import AsyncMock, PropertyMock, patch

import discord

from discord_bot.adapters.discord.bot_runner import StudentMentionDiscordClient
from tests.fakes.slash_command_ingress import make_slash_command_ingress
```

1b. Append these tests:

```python
async def test_on_guild_join_replays_guild_commands_into_joined_guild() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=make_slash_command_ingress(),
        guild_join_handler=RecordingGuildJoinHandler(),
    )
    with patch.object(client.tree, "sync", new=AsyncMock(return_value=[])) as sync:
        await client.setup_hook()
        await client.on_guild_join(FakeGuild("123", owner_id="42"))

    joined = discord.Object(id=123)
    names = {command.name for command in client.tree.get_commands(guild=joined)}
    assert "ayuda" in names
    assert "feedback" in names
    assert "actualizar-catedra" in names
    # ADR-0005: the DM-only command must never leak into a guild scope.
    assert "cambiar-materia" not in names
    synced_guild_ids = [
        call.kwargs["guild"].id
        for call in sync.await_args_list
        if call.kwargs.get("guild") is not None
    ]
    assert synced_guild_ids == [123]


def test_register_guild_command_set_captures_guild_commands() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=make_slash_command_ingress(),
    )

    client._register_guild_command_set()

    names = {command.name for command in client._guild_command_set}
    assert {"ayuda", "feedback", "actualizar-catedra"} <= names
    assert "cambiar-materia" not in names


async def test_on_guild_join_without_ingress_skips_command_sync() -> None:
    client = StudentMentionDiscordClient(intents=discord.Intents.default())
    with patch.object(client.tree, "sync", new=AsyncMock(return_value=[])) as sync:
        await client.on_guild_join(FakeGuild("123"))

    assert sync.await_count == 0


async def test_join_time_command_sync_failure_is_contained() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=make_slash_command_ingress(),
    )

    async def flaky_sync(*, guild: discord.Object | None = None) -> list[object]:
        if guild is None:
            return []
        raise RuntimeError("boom")

    with patch.object(client.tree, "sync", new=flaky_sync):
        await client.setup_hook()
        await client.on_guild_join(FakeGuild("123"))


async def test_provisioning_failure_does_not_prevent_command_sync() -> None:
    client = StudentMentionDiscordClient(
        intents=discord.Intents.default(),
        slash_command_ingress=make_slash_command_ingress(),
        guild_join_handler=FailingGuildJoinHandler(),
    )
    with patch.object(client.tree, "sync", new=AsyncMock(return_value=[])) as sync:
        await client.setup_hook()
        await client.on_guild_join(FakeGuild("123"))

    synced_guild_ids = [
        call.kwargs["guild"].id
        for call in sync.await_args_list
        if call.kwargs.get("guild") is not None
    ]
    assert synced_guild_ids == [123]
```

Why `setup_hook` in the tests: it is the real registration path — it must populate the stash before the ADR-0005 clear, and with `tree.sync` patched it makes no network calls (`slash_guild_ids_provider` is `None`, so the per-guild copy loop is skipped; the final global sync hits the mock with no `guild` kwarg).

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/adapters/discord/test_bot_runner_guild_join.py -v`
Expected: three new tests FAIL — `test_on_guild_join_replays_guild_commands_into_joined_guild` and `test_provisioning_failure_does_not_prevent_command_sync` (`synced_guild_ids == []`) and `test_register_guild_command_set_captures_guild_commands` (`AttributeError: _register_guild_command_set`). `test_on_guild_join_without_ingress_skips_command_sync` and `test_join_time_command_sync_failure_is_contained` pass trivially against the pre-fix code (the current `on_guild_join` returns before ever touching `tree.sync`); their value is post-fix regression protection. The six pre-existing tests still pass.

- [ ] **Step 3: Implement**

In `src/discord_bot/adapters/discord/bot_runner.py`:

3a. In `__init__`, after `self._startup_surface_sync_done = False`, add:

```python
        # Guild command set captured by setup_hook (before the ADR-0005 global
        # clear) so on_guild_join can republish commands for re-invited or
        # brand-new guilds — Discord drops guild commands on kick (#193).
        self._guild_command_set: tuple[
            app_commands.Command[Any, ..., Any] | app_commands.Group | app_commands.ContextMenu,
            ...,
        ] = ()
```

3b. In `setup_hook`, replace:

```python
        registered = False
        if self.slash_command_ingress is not None:
            self.slash_command_ingress.register_guild_commands(self.tree)
            registered = True
```

with:

```python
        registered = False
        if self.slash_command_ingress is not None:
            self._register_guild_command_set()
            registered = True
```

3c. Add the two methods after `setup_hook`:

```python
    def _register_guild_command_set(self) -> None:
        """Register guild commands into the global scope and stash them for joins."""
        if self.slash_command_ingress is None:
            return
        self.slash_command_ingress.register_guild_commands(self.tree)
        self._guild_command_set = tuple(self.tree.get_commands())

    async def _sync_guild_commands(self, guild_id: int) -> None:
        """Replay the stashed guild command set into one guild and sync it."""
        if not self._guild_command_set:
            return
        guild = discord.Object(id=guild_id)
        for command in self._guild_command_set:
            self.tree.add_command(command, guild=guild, override=True)
        await self.tree.sync(guild=guild)
```

3d. Replace `on_guild_join`:

```python
    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Provision subject infrastructure and republish slash commands on join."""
        if self.guild_join_handler is not None:
            owner_user_id = str(guild.owner_id) if guild.owner_id is not None else None
            try:
                await self.guild_join_handler(str(guild.id), owner_user_id)
            except Exception:
                LOGGER.exception("guild join provisioning failed for guild %s", guild.id)
        try:
            await self._sync_guild_commands(int(guild.id))
        except Exception:
            LOGGER.exception("join-time slash command sync failed for guild %s", guild.id)
```

- [ ] **Step 4: Run tests and checks**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pytest tests/unit/adapters/discord/test_bot_runner_guild_join.py -v`
Expected: 11 passed (6 pre-existing + 5 new)

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run mypy`
Expected: no errors

- [ ] **Step 5: Commit**

```bash
git add src/discord_bot/adapters/discord/bot_runner.py tests/unit/adapters/discord/test_bot_runner_guild_join.py
env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv git commit -m "Republish guild slash commands when the bot joins a guild."
```

---

### Task 2: Gate + PR

- [ ] **Step 1: Run the full gate**

Run: `env -u VIRTUAL_ENV UV_PROJECT_ENVIRONMENT=/private/tmp/discord_bot_venv uv run pre-commit run --all-files`
Expected: all 5 hooks pass

- [ ] **Step 2: Push and open the PR (ASK THE USER FIRST — outward-facing)**

```bash
git push -u origin fix/guild-join-command-sync
gh pr create --title "Republish guild slash commands when the bot joins a guild." --body "$(cat <<'EOF'
## Summary
- `setup_hook` stashes the guild command set it registers (before the ADR-0005 global clear); `on_guild_join` replays it into the joining guild's tree scope and syncs, so kick + re-invite (or a brand-new guild invited mid-process) no longer leaves the guild commandless until a restart.
- Provisioning and join-time command sync degrade independently — a failure in either is logged and contained.
- ADR-0005's two-scope model is untouched: the global scope still ends startup holding only DM commands.

Closes #193.

## Test plan
- [x] `uv run pytest tests/unit/adapters/discord/test_bot_runner_guild_join.py -v`
- [x] Pre-commit gate (ruff, mypy, import-linter, unit pytest)
- [ ] Manual: kick + re-invite the bot → guild commands usable without restarting; verify via `GET /applications/{app}/guilds/{guild}/commands`

🤖 Generated with [Claude Code](https://claude.com/claude-code)
EOF
)"
```
