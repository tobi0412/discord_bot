# Discord Bot — Multi-Agent Course Assistant

Discord-based multi-agent assistant for university courses. One bot identity and six logical agents support students and teachers across multiple subjects — tutoring, administrative orientation, follow-up, feedback, knowledge curation, and crisis escalation — with deterministic infrastructure handling routing, policy, memory, and Discord writes.

**Product source of truth:** [`docs/README.md`](docs/README.md) (invariants, glossary, read order). See also [`docs/architecture.md`](docs/architecture.md), [`docs/agents.md`](docs/agents.md), and [`docs/critical-flows.md`](docs/critical-flows.md). **Implementation vocabulary:** [`CONTEXT.md`](CONTEXT.md) (code and test naming — not product behavior).

## Prerequisites

- **Python 3.12+**
- **[uv](https://docs.astral.sh/uv/)** — package manager (lockfile: `uv.lock`)
- **Optional:** Docker or a local Postgres instance for persistence work.

## Quickstart

```bash
# Install dependencies
uv sync

# Configure environment
cp .env.example .env
# Edit .env with your local values (see Secrets policy below)

# Start local Postgres when working on persistence
docker compose up -d postgres

# Apply persistence migrations (requires Postgres and DATABASE_URL in .env)
uv run discord-bot-migrate

# Run the live Discord bot
uv run discord-bot

# Run tests
uv run pytest

# Install pre-commit hooks (recommended)
uv run pre-commit install
```

The current entry point starts the live Discord bot when required environment variables and
service credentials are configured.

For a full real Discord setup from a fresh machine, follow
[Full Real Discord Setup](#full-real-discord-setup) before running `uv run discord-bot`.

## Commands

| Task | Command |
| ---- | ------- |
| Run bot | `uv run discord-bot` or `uv run python -m discord_bot` |
| Apply DB migrations | `uv run discord-bot-migrate` (uses `DATABASE_URL`) |
| Seed a subject registry row | `uv run discord-bot-seed-subject --file subject.json` |
| Create migration revision | `uv run alembic -c src/discord_bot/adapters/persistence/alembic.ini revision -m "description"` |
| Lint | `uv run ruff check .` |
| Format | `uv run ruff format .` |
| Type-check | `uv run mypy` |
| Test | `uv run pytest` |
| Unit tests only | `uv run pytest -m "not integration"` |
| Install pre-commit | `uv run pre-commit install` |
| Run all pre-commit hooks | `uv run pre-commit run --all-files` |

## Quality gates

Local pre-commit hooks mirror the [CI workflow](.github/workflows/ci.yml): Ruff check, Ruff format check, mypy, and unit tests (`pytest -m "not integration"`). Integration tests that need Discord tokens or live services are excluded until live Discord integration is in place.

`main` requires pull requests (no direct pushes), allows **squash and merge** only, and requires the **CI** workflow (job: _Lint, type-check, unit tests_) to pass before merge. See [`CONTRIBUTING.md`](CONTRIBUTING.md#branch-protection).

## Subject Registry Seed

`subject_registry` is ops-owned bootstrap data for one subject's Discord guild, registered channels, role IDs, and stored UTC schedule fields. It is not written by A6 or Config Store.

Create a JSON file with one complete registration:

```json
{
  "subject_id": "algebra",
  "display_name": "Algebra",
  "guild_id": "123456789012345678",
  "student_public_channel_id": "123456789012345679",
  "teacher_material_channel_id": "123456789012345680",
  "teacher_digest_channel_id": "123456789012345681",
  "teacher_crisis_channel_id": "123456789012345682",
  "student_role_id": "123456789012345683",
  "teacher_role_id": "123456789012345684",
  "assistant_role_id": "123456789012345685",
  "course_timezone": "America/Argentina/Buenos_Aires",
  "quiet_hours_start": "02:00",
  "quiet_hours_end": "10:00",
  "digest_day": 0,
  "digest_hour": 14
}
```

Then run:

```bash
uv run discord-bot-seed-subject --file subject.json
```

`quiet_hours_start`, `quiet_hours_end`, `digest_day`, and `digest_hour` are stored in UTC. `digest_day` uses Monday=`0`. The command is idempotent by `subject_id`; rerunning it updates the row.

## Full Real Discord Setup

Use this checklist when you want to run the bot against an actual Discord server, local
Postgres, and a real LLM provider. "Full" here means real services end to end, not mocks.
It does not mean every product capability in `docs/` is implemented yet; the live behavior
is limited to the surfaces currently wired in code.

### 1. Create the Discord app and bot

1. Open the [Discord Developer Portal](https://discord.com/developers/applications) and
   create an application.
2. In **Bot**, create or reset the bot token and copy it into `DISCORD_TOKEN` in `.env`.
3. In **Bot > Privileged Gateway Intents**, enable **Message Content Intent** and
   **Server Members Intent**. The runtime enables both intents in code because it needs
   message text and role membership for routing.
4. In **Installation** or **OAuth2 URL Generator**, add the bot to your dev server with
   the `bot` scope. For the current real setup, grant at least:
   - View Channels
   - Send Messages
   - Send Messages in Threads
   - Read Message History
5. In Discord user settings, enable **Developer Mode** so you can right-click servers,
   channels, roles, and users to copy IDs.

### 2. Prepare the Discord server

Create or choose one dev server for one subject. Then create:

| Needed ID | Discord object |
| --------- | -------------- |
| `guild_id` | The dev server ID |
| `student_public_channel_id` | Public student channel where students mention the bot |
| `teacher_material_channel_id` | Teacher material/config channel |
| `teacher_digest_channel_id` | Teacher digest channel |
| `teacher_crisis_channel_id` | Private teacher crisis channel |
| `student_role_id` | Role assigned to test student users |
| `teacher_role_id` | Role assigned to teachers |
| `assistant_role_id` | Role assigned to teaching assistants |

Make sure the bot can view and send messages in the registered student channel. For DM
testing, the test user must share the registered server with the bot, have the
`student_role_id`, and allow DMs from server members.

### 3. Configure `.env`

Copy the example file and fill in local values:

```bash
cp .env.example .env
```

Minimum runtime variables:

| Variable | How to get it |
| -------- | ------------- |
| `DISCORD_TOKEN` | Discord Developer Portal > your application > Bot > token |
| `DATABASE_URL` | Use the Docker Compose default below, or your own Postgres URL |
| `LITELLM_MODEL_DEFAULT` | LiteLLM model alias, for example `openai/gpt-5-mini` |
| `OPENAI_API_KEY` | OpenAI dashboard API key, if using an OpenAI-backed model |
| `A3_HUMAN_REFERRAL` | Local text the admin agent uses for human referral |

`DISCORD_GUILD_ID` in `.env.example` is a local note for humans and future integration
tests; runtime subject routing comes from the `subject_registry` database row.

For the provided Docker Compose Postgres service:

```env
DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/discord_bot
```

If you choose another LiteLLM provider, set `LITELLM_MODEL_DEFAULT` to that provider's
model alias and add the provider API key expected by LiteLLM instead of `OPENAI_API_KEY`.

### 4. Install, migrate, and seed one subject

```bash
uv sync
docker compose up -d postgres
uv run discord-bot-migrate
```

Create `subject.json` with the Discord IDs you copied:

```json
{
  "subject_id": "algebra",
  "display_name": "Algebra",
  "guild_id": "123456789012345678",
  "student_public_channel_id": "123456789012345679",
  "teacher_material_channel_id": "123456789012345680",
  "teacher_digest_channel_id": "123456789012345681",
  "teacher_crisis_channel_id": "123456789012345682",
  "student_role_id": "123456789012345683",
  "teacher_role_id": "123456789012345684",
  "assistant_role_id": "123456789012345685",
  "course_timezone": "America/Argentina/Buenos_Aires",
  "quiet_hours_start": "02:00",
  "quiet_hours_end": "10:00",
  "digest_day": 0,
  "digest_hour": 14
}
```

Then seed it:

```bash
uv run discord-bot-seed-subject --file subject.json
```

### 5. Add minimal Config Store rows

The current live specialist is A3 admin. Add at least one administrative field plus
`active_evaluables` so the admin path and output policy have data:

```sql
insert into config_store_fields (subject_id, field_key, value_text, source_version)
values
  ('algebra', 'dates', 'Primer parcial: 2026-08-20.', 'demo-v1'),
  ('algebra', 'active_evaluables', '[]', 'demo-v1')
on conflict (subject_id, field_key) do update
set value_text = excluded.value_text,
    source_version = excluded.source_version;
```

With the Docker Compose database, one direct way to run that SQL is:

```bash
docker compose exec postgres psql -U user -d discord_bot
```

Paste the SQL, then quit `psql` with `\q`.

### 6. Run and test

```bash
uv run discord-bot
```

In the registered `student_public` channel, mention the bot:

```text
@bot ¿cuándo es el parcial?
```

Expected result: the bot shows Discord typing while the pipeline runs, then publishes a
cited A3 administrative answer through `OutboundDispatcher`.

Optional DM test: DM the bot the same question from a user who has the registered
student role. If the user is eligible for exactly one registered subject, the bot should
resolve it silently; if multiple registered subjects are eligible, it should ask which
subject to use.

## Live Discord Mention Demo

The primary live surface is intentionally narrow: a human mentions the bot in the registered
`student_public` channel, and the bot answers through the guarded student-turn pipeline.

Before running the demo:

1. In the Discord Developer Portal, enable **Message Content Intent** and **Server Members Intent** for the bot.
2. Fill `.env` with `DISCORD_TOKEN`, `DATABASE_URL`, `LITELLM_MODEL_DEFAULT`, and the provider API key for the configured LiteLLM model. See [Full Real Discord Setup](#full-real-discord-setup) for how to get them.
3. Start Postgres and run `uv run discord-bot-migrate`.
4. Seed one `subject_registry` row with `uv run discord-bot-seed-subject --file subject.json`.
5. Ensure Config Store has the administrative field you want to demo, plus `active_evaluables`.

For a local/dev real demo, the minimum Config Store rows look like:

```sql
insert into config_store_fields (subject_id, field_key, value_text, source_version)
values
  ('algebra', 'dates', 'Primer parcial: 2026-08-20.', 'demo-v1'),
  ('algebra', 'active_evaluables', '[]', 'demo-v1')
on conflict (subject_id, field_key) do update
set value_text = excluded.value_text,
    source_version = excluded.source_version;
```

Then run:

```bash
uv run discord-bot
```

Mention the bot in the registered student public channel:

```text
@bot ¿cuándo es el parcial?
```

Expected result: the bot shows Discord typing while the pipeline runs, then publishes a cited A3 administrative answer through `OutboundDispatcher`. In guild channels, mentions outside the registered public channel, slash commands, bot-authored messages, and empty mentions are ignored in this slice. DMs are handled by the same message gateway when the user can be resolved to one registered subject, or through a DM subject prompt when multiple registered subjects are eligible.

## Project layout

Hexagonal (ports-and-adapters) layout under `src/discord_bot/`:

```text
src/discord_bot/
  domain/           # entities, ports (interfaces)
  application/      # use cases, agents (A1–A6), pipeline
  adapters/
    discord/        # inbound events; OutboundDispatcher (only Discord writer)
    persistence/    # SQLAlchemy, Alembic, store implementations
    llm/            # LiteLLM adapter
  infrastructure/   # deterministic ports (SubjectRouter, OutputPolicy, SafetyClassifier, …)
```

Full folder rules and dependency constraints: [`docs/adr/0001-hexagonal-layout.md`](docs/adr/0001-hexagonal-layout.md). Stack choices: [`docs/adr/0000-team-sync.md`](docs/adr/0000-team-sync.md).

## Secrets policy

- **Never commit `.env`** or real tokens, API keys, or database credentials.
- Copy [`.env.example`](.env.example) to `.env` locally and fill in values for your environment.
- Shared development credentials (Discord bot token, shared Postgres, LLM keys) are provisioned by the team through a **secure channel** — not in the repository or public chat.
- `.env.example` documents required variables; it must not contain live secrets.

### GitHub Actions secrets

Do not add live credentials until the dev Discord server and shared services exist. When CI integration tests are enabled, maintainers add these as repository secrets (Settings → Secrets and variables → Actions):

| Secret | Purpose |
| ------ | ------- |
| `DISCORD_TOKEN` | Bot token for integration tests against the dev guild |
| `DISCORD_GUILD_ID` | Dev/test guild ID |
| `DATABASE_URL` | Shared or ephemeral Postgres for integration tests |
| `OPENAI_API_KEY` | LiteLLM provider key (or the key for your configured provider) |

Optional: `LITELLM_MODEL_DEFAULT`, `LITELLM_MODEL_REVIEW`, `ANTHROPIC_API_KEY` if the team uses them in CI.

## Contributing

- Use small, vertical-slice PRs; name branches like `feat/a3-config-query` or `fix/output-policy-leak`.
- Call out touched invariants when changing safety, privacy, routing, or Discord output.
- See [`CONTRIBUTING.md`](CONTRIBUTING.md) for branch naming, review expectations, and checklists.
- Human and AI contributors: read [`AGENTS.md`](AGENTS.md) before coding.

## Links

| Resource | Path |
| -------- | ---- |
| Product docs | [`docs/`](docs/) |
| Implementation vocabulary | [`CONTEXT.md`](CONTEXT.md) |
| Agent / contributor guide | [`AGENTS.md`](AGENTS.md) |
| Architecture ADR | [`docs/adr/0001-hexagonal-layout.md`](docs/adr/0001-hexagonal-layout.md) |
| Stack ADR | [`docs/adr/0000-team-sync.md`](docs/adr/0000-team-sync.md) |
| Issue tracker | [GitHub Issues](https://github.com/lgonzalezrouco/discord_bot/issues) |
