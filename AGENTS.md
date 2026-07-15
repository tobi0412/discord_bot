# Agent and contributor guide

How humans and AI coding agents should work in this repository.

## Required read order

Before implementing features, read in this order:

1. [`docs/README.md`](docs/README.md) — product goal, invariants, glossary
2. [`docs/architecture.md`](docs/architecture.md) — system boundaries, stores, infrastructure
3. [`docs/agents.md`](docs/agents.md) — A1–A6 contracts
4. [`docs/critical-flows.md`](docs/critical-flows.md) — turn lifecycle, safety, privacy, follow-up
5. [`docs/adr/0001-hexagonal-layout.md`](docs/adr/0001-hexagonal-layout.md) + [`docs/adr/0004-langgraph-and-tool-calling.md`](docs/adr/0004-langgraph-and-tool-calling.md) — folder layout and dependency rules (ADR-0004 supersedes ADR-0001 rule #2: six folders; `graph/` may import LangGraph)
6. [`CONTEXT.md`](CONTEXT.md) — implementation vocabulary for code, tests, and issues (not product behavior)

Stack defaults: [`docs/adr/0000-team-sync.md`](docs/adr/0000-team-sync.md).

## Non-negotiable invariants

Short list — full definitions live in [`docs/README.md`](docs/README.md):

- Every interaction belongs to exactly one `subject_id`; stores and memory are partitioned accordingly.
- Student memory is isolated by `user_id + subject_id`.
- DM-origin content never appears in public output unless the student explicitly requests a traced transfer of a specific fragment.
- **No agent writes directly to Discord.** `OutboundDispatcher` (in `adapters/discord/`) is the only writer.
- `OutputPolicy` must approve publishable output and enforce privacy and pedagogical limits.
- The bot never grades, officially corrects work, or gives a complete evaluable solution in one response.
- Crisis handling is separate from tutoring, feedback, and analytics; it creates restricted crisis cases and pauses pro-active follow-up.
- **Fail closed:** if `SafetyClassifier`, `OutputPolicy`, or `OutboundDispatcher` cannot run, do not publish a substantive answer.

## Code conventions

Follow the six-folder layout in [ADR-0004 §3](docs/adr/0004-langgraph-and-tool-calling.md) (which supersedes ADR-0001 rule #2). Dependency order inward: `main → graph → {application, infrastructure} → domain`; `adapters → domain`; `main → adapters`.

| Layer                     | May import                                                      | Must not import                                                              |
| ------------------------- | -------------------------------------------------------------- | --------------------------------------------------------------------------- |
| `domain`                  | stdlib                                                          | any SDK; `application`, `infrastructure`, `graph`, `adapters`               |
| `application`             | `domain`, stdlib                                               | any SDK incl. `langgraph`/`langchain`; `graph`, `infrastructure`, `adapters` |
| `infrastructure`          | `domain`, stdlib                                               | any SDK incl. `langgraph`/`langchain`; `application`, `graph`, `adapters`   |
| `graph`                   | `langgraph`, `langchain(_openai)`, `domain`, `application`, stdlib | `adapters`; direct `discord`/`sqlalchemy`/`litellm`; concrete checkpointer/store construction (→ `main`) |
| `adapters`                | `domain`, I/O SDKs (`discord`, `sqlalchemy`, pgvector)         | `application`, `infrastructure`, `graph`                                    |
| `main` (composition root) | all layers                                                     | —                                                                           |

Additional rules:

- These boundaries are enforced by **import-linter** (`uv run lint-imports`, in the pre-commit gate + CI) — protected by folder, not vigilance.
- External dependencies used by `application`/`infrastructure` are **ports** in `domain/ports/`; `adapters/` and `infrastructure/` implement them. `graph/` may import `langgraph`/`langchain` directly.
- Agents (A1–A6) are concrete classes in `graph/agents/` — not ports in `domain`.
- LiteLLM model names come from `LITELLM_MODEL_DEFAULT` / `LITELLM_MODEL_REVIEW` env aliases (via the LangGraph model layer at the proxy) — never hard-coded in agent logic.
- Prefer vertical slices (one testable flow across layers) over splitting purely by agent or layer.

## Tooling commands

```bash
uv sync                              # install deps
uv run discord-bot                   # run entry point
uv run discord-bot-migrate           # apply Alembic migrations (DATABASE_URL)
uv run pre-commit install            # install local quality hooks
uv run pre-commit run --all-files    # run full local gate
uv run ruff check .                  # lint
uv run ruff format .                 # format
uv run mypy                          # type-check
uv run pytest                        # all tests
uv run pytest -m "not integration"   # unit tests only
```

## When to update which doc

| Change type                                | Update                                                                      |
| ------------------------------------------ | --------------------------------------------------------------------------- |
| Product behavior, invariants, flows        | `docs/` (architecture, agents, critical-flows)                              |
| Stack or structural layout decision        | New ADR in `docs/adr/`                                                      |
| Contributor workflow, agent rules          | `AGENTS.md`                                                                 |
| Onboarding, install, commands              | `README.md`                                                                 |
| Team PR/review process                     | `CONTRIBUTING.md`                                                           |
| Implementation jargon from coding sessions | `CONTEXT.md` (update when terms crystallize — do **not** copy `docs/` here) |

Do not duplicate product truth from `docs/` into root-level files. Link instead.

## Agent skills

Skills: [`.agents/skills/`](.agents/skills/) (Cursor), [`.claude/skills/`](.claude/skills/) (Claude Code). Entry point: `/slice`. Pipeline: [`docs/agents/workflow.md`](docs/agents/workflow.md).

### Issue tracker

GitHub Issues via `gh` CLI; external PRs are not a triage surface. See [`docs/agents/issue-tracker.md`](docs/agents/issue-tracker.md).

### Triage labels

Default vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See [`docs/agents/triage-labels.md`](docs/agents/triage-labels.md).

### Domain docs

Single-context: `CONTEXT.md` at repo root + `docs/adr/`. See [`docs/agents/domain.md`](docs/agents/domain.md).

## Secrets

Never commit `.env` or live credentials. See [`README.md`](README.md#secrets-policy) and [`.env.example`](.env.example).
