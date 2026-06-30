# Discord Bot — Multi-Agent Course Assistant

Discord-based multi-agent assistant for university courses. One bot identity and six logical agents support students and teachers across multiple subjects — tutoring, administrative orientation, follow-up, feedback, knowledge curation, and crisis escalation — with deterministic infrastructure handling routing, policy, memory, and Discord writes.

**Product source of truth:** [`docs/README.md`](docs/README.md) (invariants, glossary, read order). See also [`docs/architecture.md`](docs/architecture.md), [`docs/agents.md`](docs/agents.md), and [`docs/critical-flows.md`](docs/critical-flows.md). **Implementation vocabulary:** [`CONTEXT.md`](CONTEXT.md) (code and test naming — not product behavior).

## Prerequisites

- **Python 3.12+**
- **[uv](https://docs.astral.sh/uv/)** — package manager (lockfile: `uv.lock`)
- **Optional:** Docker or a local Postgres instance for persistence work (not required for the current skeleton)

## Quickstart

```bash
# Install dependencies
uv sync

# Configure environment
cp .env.example .env
# Edit .env with your local values (see Secrets policy below)

# Apply persistence migrations (requires Postgres and DATABASE_URL in .env)
uv run discord-bot-migrate

# Run the skeleton entry point
uv run discord-bot

# Run tests
uv run pytest

# Install pre-commit hooks (recommended)
uv run pre-commit install
```

The current entry point prints a skeleton message and exits — live Discord integration arrives later.

## Commands

| Task | Command |
| ---- | ------- |
| Run bot | `uv run discord-bot` or `uv run python -m discord_bot` |
| Apply DB migrations | `uv run discord-bot-migrate` (uses `DATABASE_URL`) |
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
