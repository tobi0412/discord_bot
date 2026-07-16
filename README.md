# Discord Bot — Multi-Agent Course Assistant

Discord-based multi-agent assistant for university courses. Product behavior and invariants live in [`docs/`](docs/) — start with [`docs/README.md`](docs/README.md). Code naming and test vocabulary: [`CONTEXT.md`](CONTEXT.md). Contributors: [`AGENTS.md`](AGENTS.md).

## Prerequisites

- **[Docker](https://docs.docker.com/get-docker/) with Compose v2** — primary way to run Postgres, migrations, and the bot.
- **Optional (host workflow):** Python 3.12+ and **[uv](https://docs.astral.sh/uv/)**.

## Quickstart

```bash
cp .env.example .env   # fill required values (see below)
docker compose up -d   # builds on first run; starts postgres → migrate → bot
docker compose logs -f bot
```

Compose starts `postgres`, runs `migrate` (Alembic, then exits), then starts `bot`. Inside the network, `DATABASE_URL` is overridden to host `postgres`; the `localhost` value in `.env` is for the host-based `uv` workflow only.

```bash
docker compose up -d --build   # rebuild after code or dependency changes
docker compose down            # stop (add -v to drop the DB volume)
```

## Environment

Required to start the bot:

| Variable | Notes |
| -------- | ----- |
| `DISCORD_TOKEN` | [Discord Developer Portal](https://discord.com/developers/applications) → Bot → token |
| `DATABASE_URL` | `postgresql+psycopg://user:password@localhost:5432/discord_bot` for Compose Postgres |
| `LITELLM_MODEL_DEFAULT` | LiteLLM alias, e.g. `openai/gpt-5-mini` |
| Provider API key | `OPENAI_API_KEY` (or the key for your chosen provider) |

Optional: `A3_HUMAN_REFERRAL`, the LiteLLM proxy settings, and LangSmith's
`LANGSMITH_API_KEY` / `LANGSMITH_PROJECT`. Tracing is environment-driven; local
and CI runs keep `LANGSMITH_TRACING=false`, while inputs and outputs remain hidden
globally with `LANGSMITH_HIDE_INPUTS=true` and `LANGSMITH_HIDE_OUTPUTS=true`.
See [`.env.example`](.env.example). `DISCORD_GUILD_ID` is a local note only —
runtime routing uses `subject_registry`.

**Secrets:** never commit `.env` or live credentials. Copy [`.env.example`](.env.example) locally; team-shared dev secrets go through a secure channel, not the repo.

## Discord setup (one-time)

1. Create a Discord application and bot; copy the token to `DISCORD_TOKEN`.
2. Enable **Message Content Intent** and **Server Members Intent** (Bot settings).
3. Invite the bot to your dev server (`bot` scope) with at least: View Channels, Send Messages, Send Messages in Threads, Read Message History.
4. Enable **Developer Mode** in Discord if you need to copy channel/role IDs for manual seeding.

## First working answer

Starting the bot is not enough — it also needs database rows before it can publish replies.

### 1. Register the subject (`subject_registry`)

**Automatic (recommended):** invite the bot to your server. On guild join it creates or discovers channels and roles by name, then writes the row:

| Surface | Discord name |
| ------- | -------------- |
| Student public channel | `bot-estudiantes` |
| Teacher material channel | `bot-material-docente` |
| Teacher digest channel | `bot-feedback-docente` |
| Teacher crisis channel | `bot-crisis-docente` |
| Student / teacher / assistant roles | `Estudiante` / `Docente` / `Ayudante` |

`subject_id` is a slug of the guild name (with a guild-id suffix on collision). If permissions block setup, fix the bot role and restart, or use manual seed below.

**Manual fallback:** edit [`subject.json`](subject.json) with your Discord IDs, then:

```bash
docker compose run --rm seed
# or: uv run discord-bot-seed-subject --file subject.json
```

Idempotent by `subject_id`; schedule fields (`quiet_hours_*`, `digest_day`, `digest_hour`) are stored in UTC (`digest_day`: Monday = `0`).

### 2. Seed course config (`config_store_fields`)

The live admin specialist (A3) reads Config Store. Without these rows, `OutputPolicy` **fails closed** and the bot publishes nothing:

- `active_evaluables` — required; `[]` is valid.
- At least one admin field (e.g. `dates`) for A3 to cite.

**Production:** teachers post `/actualizar-catedra <texto>` in the teacher-material channel; A6 proposes a draft and publishes after confirmation.

**Local demo (SQL bypass):** replace `your-subject-id` with your `subject_id`:

```bash
docker compose exec postgres psql -U user -d discord_bot
```

```sql
insert into config_store_fields (subject_id, field_key, value_text, source_version)
values
  ('your-subject-id', 'dates', 'Primer parcial: 2026-08-20.', 'demo-v1'),
  ('your-subject-id', 'active_evaluables', '[]', 'demo-v1')
on conflict (subject_id, field_key) do update
set value_text = excluded.value_text,
    source_version = excluded.source_version;
```

### 3. Test

In the registered student public channel:

```text
@bot ¿cuándo es el parcial?
```

Expected: typing indicator, then a cited A3 answer. DMs work when the user maps to exactly one registered subject.

## Local development (no Docker for the bot)

```bash
uv sync
docker compose up -d postgres
uv run discord-bot-migrate
uv run discord-bot
```

## Commands

| Task | Command |
| ---- | ------- |
| Start full stack | `docker compose up -d` |
| Rebuild and restart | `docker compose up -d --build` |
| Tail bot logs | `docker compose logs -f bot` |
| Seed subject (manual) | `docker compose run --rm seed` |
| Stop stack | `docker compose down` (add `-v` to drop DB volume) |
| Run bot on host | `uv run discord-bot` |
| Apply migrations | `uv run discord-bot-migrate` |
| Seed subject on host | `uv run discord-bot-seed-subject --file subject.json` |
| Lint / format / types | `uv run ruff check .` / `uv run ruff format .` / `uv run mypy` |
| Tests | `uv run pytest` (unit only: `uv run pytest -m "not integration"`) |
| Pre-commit | `uv run pre-commit install` / `uv run pre-commit run --all-files` |
| New migration | `uv run alembic -c src/discord_bot/adapters/persistence/alembic.ini revision -m "description"` |

## Quality and contributing

Pre-commit mirrors [CI](.github/workflows/ci.yml): Ruff, mypy, unit tests. `main` requires PRs and passing CI — see [`CONTRIBUTING.md`](CONTRIBUTING.md).

Small vertical-slice PRs; call out changes to safety, privacy, routing, or Discord output. Read [`AGENTS.md`](AGENTS.md) before coding.

## Layout

Six-folder layout under `src/discord_bot/` (`domain`, `application`, `infrastructure`, `graph`, `adapters`, `main`). Rules: [`docs/adr/0004-langgraph-and-tool-calling.md`](docs/adr/0004-langgraph-and-tool-calling.md) §3 (supersedes [`docs/adr/0001-hexagonal-layout.md`](docs/adr/0001-hexagonal-layout.md) rule #2); enforced by `uv run lint-imports`. Stack: [`docs/adr/0000-team-sync.md`](docs/adr/0000-team-sync.md).

## Links

| Resource | Path |
| -------- | ---- |
| Product docs | [`docs/`](docs/) |
| Architecture | [`docs/architecture.md`](docs/architecture.md) |
| Agents (A1–A6) | [`docs/agents.md`](docs/agents.md) |
| Critical flows | [`docs/critical-flows.md`](docs/critical-flows.md) |
| Issues | [GitHub Issues](https://github.com/lgonzalezrouco/discord_bot/issues) |
