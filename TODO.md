# Repo setup checklist

Track progress before partners start coding. Work top to bottom; items within a phase can often be done in parallel.

**Context:** 5 people · Python · Postgres · `discord.py` · LiteLLM · GitHub Issues · Cursor + Claude Code · dev Discord server in Phase 6 · flexible timeline.

**Domain docs are done.** `docs/README.md`, `architecture.md`, `agents.md`, and `critical-flows.md` are the product source of truth. Do not duplicate them — link to them.

---

## Phase 0 — Team sync

Stack defaults **confirmed** — see [`docs/adr/0000-team-sync.md`](docs/adr/0000-team-sync.md).

### Decision table

| Decision         | Final choice                                                      | Notes                                         |
| ---------------- | ----------------------------------------------------------------- | --------------------------------------------- |
| Database         | **PostgreSQL**                                                    | SQLite for throwaway local tests only.        |
| ORM / migrations | **SQLAlchemy 2.x + Alembic**                                      | Models/migrations in `adapters/persistence/`. |
| Discord library  | **`discord.py`**                                                  | Pin version in Phase 1.                       |
| LiteLLM          | **`LITELLM_MODEL_DEFAULT`** + optional **`LITELLM_MODEL_REVIEW`** | No hard-coded providers in agent logic.       |
| Issue tracker    | **GitHub Issues**                                                 | This repo.                                    |

### Phase 0 checklist

- [x] Stack decisions confirmed
- [x] Recorded in [`docs/adr/0000-team-sync.md`](docs/adr/0000-team-sync.md)
- [x] Phase 1 unblocked (no need to reopen DB, ORM, Discord, or issue tracker)

---

## Phase 1 — Stack & project skeleton (unblocks coding)

### Dependencies & tooling baseline

- [x] Pin core dependencies in `pyproject.toml`: `discord.py`, LiteLLM, Postgres driver, SQLAlchemy + Alembic, test/lint tools (per Phase 0 decisions)
- [x] Choose package manager (`uv` recommended) and commit lockfile (`uv.lock`)
- [x] Add dev dependencies: `pytest`, `ruff`, `mypy` (and any pytest plugins you need)
- [x] Configure `[tool.ruff]`, `[tool.mypy]`, and `[tool.pytest.ini_options]` in `pyproject.toml`
- [x] Replace placeholder `main.py` with a minimal entry point that matches the chosen layout

### Hexagonal folder scaffold

- [x] Create source layout:

  ```text
  src/discord_bot/
    domain/           # entities, ports (interfaces), domain services
    application/      # use cases / orchestration (agents as application services)
    adapters/
      discord/        # inbound: events, slash commands
      persistence/    # outbound: stores
      llm/            # outbound: LiteLLM
    infrastructure/   # deterministic components (SubjectRouter, OutputPolicy, etc.)
  ```

- [x] Add `__init__.py` (or namespace package config) so imports work
- [x] Write `docs/adr/0001-hexagonal-layout.md` — map architecture doc components to folders; note SOLID/hexagonal rules for this repo
- [x] Optional: add empty `tests/` mirroring `src/` structure (`unit/`, `integration/`)

### Environment & secrets

- [x] Create `.env.example` with all required vars (e.g. `DISCORD_TOKEN`, `DISCORD_GUILD_ID`, LiteLLM keys, `DATABASE_URL`)
- [x] Document secrets policy in README — never commit `.env`, who provisions shared dev keys
- [x] Ensure `.env` is in `.gitignore` (already has `.venv`; add `.env` if missing)

### License

- [x] Add `LICENSE` (MIT is fine unless the course requires otherwise)

---

## Phase 2 — Documentation entry points

### README.md (currently empty)

- [x] One-paragraph project summary + link to `docs/README.md`
- [x] Prerequisites (Python 3.12, `uv`, optional Docker for Postgres)
- [x] Quickstart: `uv sync` → copy `.env.example` → run bot / tests
- [x] Project layout (hexagonal folders, link to ADR-0001)
- [x] Commands: lint, type-check, test, run
- [x] Contributing summary (branch naming, PR expectations, link to `CONTRIBUTING.md` if separate)
- [x] Links: `docs/`, `AGENTS.md`, issue tracker URL

### AGENTS.md + CLAUDE.md

- [x] Create `AGENTS.md` — how human and AI agents work in this repo:
  - Read order: `docs/README.md` → `architecture.md` → `agents.md` → `critical-flows.md` → ADR-0001
  - Non-negotiable invariants (short list + pointer to `docs/README.md`)
  - Code conventions: hexagonal layout, no agent writes directly to Discord, fail-closed rules
  - Tooling commands (lint, test, run)
  - When to update `docs/` vs add an ADR vs update optional `CONTEXT.md`
- [x] Create `CLAUDE.md` — single line or short pointer: read and follow `AGENTS.md`

### Optional: CONTEXT.md

- [ ] Create empty or stub `CONTEXT.md` only if needed for implementation jargon that emerges during coding (Matt Pocock's `/grill-with-docs` can maintain this). Do **not** copy `docs/` content here.

### CONTRIBUTING.md (optional but helpful for 5 people)

- [x] Branch naming (e.g. `feat/a3-config-query`)
- [x] PR size — small, vertical slices
- [x] Review expectations
- [x] Reference invariants in PR descriptions when touching safety, privacy, or routing

---

## Phase 3 — Quality gates

### Pre-commit

- [x] Add `.pre-commit-config.yaml` with hooks mirroring local dev: `ruff check`, `ruff format`, `mypy`, `pytest` (or a subset for speed)
- [x] Document install: `pre-commit install`
- [x] Optional: use Matt Pocock's `setup-pre-commit` skill as inspiration, adapted for Python

### CI pipeline (GitHub Actions)

- [x] Workflow on push/PR: install deps → ruff → mypy → pytest
- [x] Cache dependencies (`uv` or pip cache)
- [x] Integration tests that need `DISCORD_TOKEN` / live guild — mark as skipped or optional until Phase 6
- [x] Require CI green before merge (branch protection rule on GitHub)

### GitHub repository setup (optional)

- [x] Create the GitHub remote and push the default branch (e.g. `main`)
- [x] Confirm CI workflow runs green on the first push (uses `actions/checkout@v7`, `astral-sh/setup-uv@v8.1.0` per current docs)
- [x] Add the GitHub Issues URL to [`README.md`](README.md) and [`CONTRIBUTING.md`](CONTRIBUTING.md)
- [x] Enable branch protection on the default branch — require the **CI** status check before merge (see [`CONTRIBUTING.md`](CONTRIBUTING.md))
- [x] Set repository description, topics, and default branch name if the team uses conventions beyond `main`
- [ ] Configure collaborator access and (optional) team code-review assignment rules
- [x] Add repository secrets placeholder list in team docs — live tokens wait until Phase 6 (`DISCORD_TOKEN`, shared Postgres, LLM keys)

---

## Phase 4 — Agent skills (Cursor + Claude Code)

Install from [mattpocock/skills](https://github.com/mattpocock/skills):

```bash
npx skills@latest add mattpocock/skills
```

Select **both** Cursor and Claude Code as install targets.

### Run once per repo

- [ ] Install skills via `npx skills@latest add mattpocock/skills`
- [ ] Run `/setup-matt-pocock-skills` in agent — configure issue tracker, triage labels, docs paths

### Recommended skills for daily use

- [ ] **User-invoked:** `/grill-with-docs` — before major features
- [ ] **User-invoked:** `/to-issues` — break plan into vertical-slice issues
- [ ] **User-invoked:** `/to-prd` — only if you need a formal PRD from conversation
- [ ] **Model-invoked:** `tdd` — red-green-refactor
- [ ] **Model-invoked:** `diagnosing-bugs`
- [ ] **Model-invoked:** `codebase-design` — supports hexagonal / deep modules

### Project-specific skill (after first code lands)

- [ ] Create `.cursor/skills/hexagonal-module/` (or equivalent) — implement a module following ADR-0001, invariants, and folder layout
- [ ] Mirror or document same skill for Claude Code if paths differ

---

## Phase 5 — Work breakdown (backlog)

Do **not** split purely by agent (6 agents + heavy infrastructure, 5 people). Prefer **vertical slices** — each touches layers but delivers something testable.

### Suggested first slices (adapt after team sync)

- [ ] Bot boots, connects, responds to ping (Discord adapter + minimal application shell)
- [ ] `SubjectRouter`: `guild_id → subject_id` resolution
- [ ] One store end-to-end (e.g. Config Store): port + persistence adapter + tests
- [ ] One agent flow end-to-end (e.g. A3 admin query → Config Store → `OutputPolicy` → `OutboundDispatcher`) with fakes/mocks
- [ ] Safety path: `SafetyClassifier` + fail-closed when infrastructure unavailable

### Issue tracker setup

- [x] Create GitHub labels (or Linear equivalent): `infrastructure`, `agent`, `adapter`, `safety`, `good-first-issue`
- [ ] Run `/to-issues` on architecture docs or paste slices above into issues
- [ ] Assign owners when filing issues
- [ ] Milestone: "MVP — one subject, one public channel, one DM flow"

---

## Phase 6 — Dev Discord & integration testing (can lag)

- [ ] Create shared dev Discord server / test guild
- [ ] Register bot application, invite to test guild, share token via secure channel
- [ ] Document channel/role setup matching `docs/architecture.md` (student public, DM, teacher material, digest, crisis)
- [ ] Add integration tests gated on env vars (`pytest -m integration` or `DISCORD_TOKEN` present)
- [ ] Enable integration job in CI once secrets are in GitHub Actions

---

## Phase 7 — Testing strategy (document in README or `docs/testing.md`)

- [ ] **Unit tests** — domain + application with fakes; no Discord needed
- [ ] **Adapter tests** — Discord / LiteLLM / DB behind ports; fixtures or recorded responses
- [ ] **Integration tests** — require dev guild; skip in CI until Phase 6
- [ ] Document how to run: `uv run pytest`, `uv run pytest -m "not integration"`, etc.

---

## Definition of done — "partners can start"

Minimum before calling the repo ready:

- [x] Phase 0 complete — [`docs/adr/0000-team-sync.md`](docs/adr/0000-team-sync.md)
- [x] Phase 1 complete — deps, scaffold, `.env.example`, ADR-0001
- [x] Phase 2 complete — `README.md`, `AGENTS.md`, `CLAUDE.md`
- [x] Phase 3 complete — pre-commit + CI (unit tests passing on empty/minimal suite is fine)
- [ ] Phase 5 — at least first 3–5 issues filed and assigned

Can follow later without blocking day-one coding:

- Phase 4 skills (helpful but not blocking)
- Phase 6 dev Discord
- Phase 7 full integration test suite
- Custom hexagonal implementation skill

---

## Quick reference — doc ownership

| File         | Purpose                                                              |
| ------------ | -------------------------------------------------------------------- |
| `docs/`      | Product + architecture truth (done)                                  |
| `AGENTS.md`  | How to work in this repo (human + AI)                                |
| `CLAUDE.md`  | Pointer to `AGENTS.md` only                                          |
| `CONTEXT.md` | Optional implementation jargon from coding sessions                  |
| `docs/adr/`  | Stack and structural ADRs (`0000-team-sync.md`, ADR-0001 in Phase 1) |
| `TODO.md`    | This checklist — delete or archive when setup is complete            |
