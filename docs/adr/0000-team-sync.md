# ADR-0000: Stack defaults

**Status:** Accepted  
**Date:** 2026-06-29  
**Deciders:** Team

## Context

Before scaffolding the project skeleton, the team agreed on database, ORM, Discord SDK, LLM integration, and issue tracking. The architecture in `docs/architecture.md` requires multi-tenant `subject_id` isolation, versioned stores, crisis audit, and fail-closed safety paths.

## Decision

### Database

- **Choice:** PostgreSQL
- **Rationale:** `subject_id` store partitioning, `user_id + subject_id` memory isolation, versioned KB/Config, crisis audit records, and future concurrency.
- **Local dev:** Postgres via Docker or a shared dev instance. SQLite is acceptable only for isolated throwaway tests — not the shared project default.
- **Connection:** `DATABASE_URL` (documented in `.env.example`)

### ORM & migrations

- **Choice:** SQLAlchemy 2.x + Alembic
- **Rationale:** Hexagonal layout — domain/application depend on ports; `adapters/persistence/` owns SQLAlchemy models and migration scripts.
- **Driver:** `asyncpg` or `psycopg` (pinned in `pyproject.toml`)

### Discord

- **Choice:** `discord.py`
- **Version:** Pin exact version in `pyproject.toml`

### LLM (LiteLLM)

- **Pattern:** Model names via env/config **aliases** — agent logic must not hard-code provider or model IDs.
- **Env vars:**
  - `LITELLM_MODEL_DEFAULT` — default model for development
  - `LITELLM_MODEL_REVIEW` (optional) — stronger model for escalation or review
  - `LITELLM_BASE_URL` — LiteLLM proxy OpenAI-compatible endpoint
  - `LITELLM_API_KEY` — API key for the LiteLLM proxy
- **Adapter location:** `src/discord_bot/adapters/llm/`

Example `.env` shape:

```env
LITELLM_MODEL_DEFAULT=openai/gpt-4o-mini
LITELLM_MODEL_REVIEW=openai/gpt-4o
LITELLM_BASE_URL=https://your-litellm-proxy/v1
LITELLM_API_KEY=...
```

API keys and Discord tokens live in `.env` locally and are never committed. Provision when you need live integration (LLM in development; Discord token when live integration testing begins).

### Issue tracker

- **Choice:** GitHub Issues on this repository

## Summary table

| Area             | Choice                         |
| ---------------- | ------------------------------ |
| Database         | PostgreSQL                     |
| ORM / migrations | SQLAlchemy 2.x + Alembic       |
| Discord          | `discord.py`                   |
| LLM              | LiteLLM with env model aliases |
| Issue tracker    | GitHub Issues                  |

## Consequences

**Positive**

- The project skeleton can pin dependencies and scaffold persistence without reopening stack questions.
- Hexagonal boundaries stay clean: ports in domain/application, SQLAlchemy and `discord.py` in adapters.
- LiteLLM aliases allow swapping providers without touching agent logic.

**Negative / trade-offs**

- Postgres requires Docker or a shared dev DB; SQLite-only local setup is not supported as the team default.
- SQLAlchemy + Alembic is more ceremony than SQLModel for a small team, but fits adapter-owned persistence.

## References

- [`docs/architecture.md`](../architecture.md)
