# Discord Bot — Multi-Agent Course Assistant

A Discord bot that helps university students and teachers with course questions, admin info, and feedback — using six specialized agents behind a single bot identity.

**Product behavior and invariants:** [`docs/README.md`](docs/README.md)  
**Code vocabulary and tests:** [`CONTEXT.md`](CONTEXT.md)  
**Contributing:** [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`AGENTS.md`](AGENTS.md)

---

## Before you start

Check off everything below before running the bot.

### Accounts and tools

- [ ] **Docker** with Compose v2 — [install guide](https://docs.docker.com/get-docker/)
- [ ] **Python 3.12+** and **[uv](https://docs.astral.sh/uv/)** — only if you run the bot on the host instead of in Docker
- [ ] A **Discord server** where you can invite a dev bot

### Discord application (one-time)

1. Create an application in the [Discord Developer Portal](https://discord.com/developers/applications) and add a bot.
2. Copy the bot token → you will set `DISCORD_TOKEN`.
3. Under **Bot**, enable **Message Content Intent** and **Server Members Intent**.
4. Invite the bot to your server (`bot` scope) with at least: View Channels, Send Messages, Send Messages in Threads, Read Message History.
5. Optional: enable **Developer Mode** in Discord (Settings → Advanced) to copy channel and role IDs for manual seeding.

### Environment file

```bash
cp .env.example .env
```

Fill in these **required** values:

| Variable | What to put |
| -------- | ----------- |
| `DISCORD_TOKEN` | Bot token from the Developer Portal |
| `DATABASE_URL` | `postgresql+psycopg://user:password@localhost:5432/discord_bot` (matches Compose Postgres) |
| `LITELLM_MODEL_DEFAULT` | LiteLLM alias, e.g. `openai/gpt-5-mini` |
| `LITELLM_BASE_URL` | LiteLLM proxy OpenAI-compatible endpoint, e.g. `https://your-litellm-proxy/v1` |
| `LITELLM_API_KEY` | API key for the LiteLLM proxy |
| `OPENAI_API_KEY` | Provider key for your chosen model (when the proxy forwards to that provider) |

> **Secrets:** never commit `.env` or live credentials. Team-shared dev secrets go through a secure channel, not the repo.

---

## Run the stack

Pick **one** workflow. Both need Postgres and migrations; only the bot process runs on the host in the uv path.

### Option A — Docker (recommended)

```bash
docker compose up -d          # postgres → migrate → bot
docker compose logs -f bot    # follow logs
```

- First run builds images automatically.
- Inside Compose, `DATABASE_URL` points at the `postgres` service. The `localhost` value in `.env` is for the host-based workflow only.

```bash
docker compose up -d --build  # after code or dependency changes
docker compose down           # stop (add -v to drop the DB volume)
```

### Option B — Bot on host (uv)

```bash
uv sync
docker compose up -d postgres   # DB only
uv run discord-bot-migrate
uv run discord-bot
```

Use the `localhost` `DATABASE_URL` from `.env` for this path.

---

## Get your first reply

Starting the bot is **not** enough. It also needs database rows before it can publish answers.

### Step 1 — Register the subject

The bot routes every message to a `subject_id`. Register your Discord server in `subject_registry`.

**Automatic (recommended):** invite the bot to your server. On guild join it creates or discovers channels and roles by name:

| Surface | Discord name |
| ------- | -------------- |
| Student public channel | `bot-estudiantes` |
| Teacher material channel | `bot-material-docente` |
| Teacher digest channel | `bot-feedback-docente` |
| Teacher crisis channel | `bot-crisis-docente` |
| Student / teacher / assistant roles | `Estudiante` / `Docente` / `Ayudante` |

`subject_id` is a slug of the guild name (with a guild-id suffix on collision). If setup fails because of permissions, fix the bot role and restart — or use manual seed below.

**Manual fallback:** edit [`subject.json`](subject.json) with your Discord IDs, then:

```bash
docker compose run --rm seed
# or on host:
uv run discord-bot-seed-subject --file subject.json
```

Seeding is idempotent by `subject_id`. Schedule fields (`quiet_hours_*`, `digest_day`, `digest_hour`) are stored in UTC (`digest_day`: Monday = `0`).

### Step 2 — Seed course config

The admin specialist (A3) reads **Config Store**. Without these rows, `OutputPolicy` **fails closed** and the bot publishes nothing:

- `active_evaluables` — required; `[]` is valid
- At least one admin field (e.g. `dates`) for A3 to cite

**Production:** teachers post `/actualizar-catedra <texto>` in the teacher-material channel; A6 proposes a draft and publishes after confirmation.

**Local demo (SQL):** replace `your-subject-id` with your `subject_id`:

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

### Step 3 — Test

In the registered student public channel:

```text
@bot ¿cuándo es el parcial?
```

**Expected:** typing indicator, then a cited A3 answer. DMs work when the user maps to exactly one registered subject.

---

## Commands

| Task | Command |
| ---- | ------- |
| Start full stack (Docker) | `docker compose up -d` |
| Rebuild and restart | `docker compose up -d --build` |
| Tail bot logs | `docker compose logs -f bot` |
| Seed subject (manual) | `docker compose run --rm seed` |
| Stop stack | `docker compose down` (add `-v` to drop DB volume) |
| Run bot on host | `uv run discord-bot` |
| Apply migrations (host) | `uv run discord-bot-migrate` |
| Seed subject (host) | `uv run discord-bot-seed-subject --file subject.json` |
| Lint / format / types | `uv run ruff check .` · `uv run ruff format .` · `uv run mypy` |
| Tests | `uv run pytest` (unit only: `uv run pytest -m "not integration"`) |
| Pre-commit | `uv run pre-commit install` · `uv run pre-commit run --all-files` |
| New migration | `uv run alembic -c src/discord_bot/adapters/persistence/alembic.ini revision -m "description"` |

Pre-commit mirrors [CI](.github/workflows/ci.yml). `main` requires PRs and passing checks — see [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

## Architecture

Six logical agents (A1–A6) share one Discord identity. No agent writes to Discord directly — `OutboundDispatcher` is the only writer. `OutputPolicy` and `SafetyClassifier` gate every publishable reply.

**Code layout** under `src/discord_bot/`: `domain` → `application` / `infrastructure` → `graph` → `adapters` → `main` (composition root). Import rules: [`docs/adr/0004-langgraph-and-tool-calling.md`](docs/adr/0004-langgraph-and-tool-calling.md) §3; enforced by `uv run lint-imports`.

| Topic | Doc |
| ----- | --- |
| System boundaries and stores | [`docs/architecture.md`](docs/architecture.md) |
| Agent contracts (A1–A6) | [`docs/agents.md`](docs/agents.md) |
| Turn lifecycle, safety, privacy | [`docs/critical-flows.md`](docs/critical-flows.md) |
| Stack choices | [`docs/adr/0000-team-sync.md`](docs/adr/0000-team-sync.md) |
| Issues | [GitHub Issues](https://github.com/lgonzalezrouco/discord_bot/issues) |
