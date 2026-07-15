# ADR-0001: Hexagonal source layout

**Status:** Accepted (dependency rule #2 amended by [ADR-0004](0004-langgraph-and-tool-calling.md))  
**Date:** 2026-06-29  
**Deciders:** Team

> **Amended by [ADR-0004](0004-langgraph-and-tool-calling.md) (2026-07-11).**
> Dependency rule #2 is relaxed to allow `langgraph`/`langchain` in a **new
> `graph/` orchestration layer carved out of `application/`** (six folders total;
> `application/` and `infrastructure/` are retained and stay SDK-free). See
> ADR-0004 §3 for the current dependency table. The invariants below — subject
> isolation, sole-writer `OutboundDispatcher`, fail-closed safety/policy — still
> hold and are preserved as explicit graph nodes and a thin `domain/` core.

## Context

The stack defaults are locked in [`0000-team-sync.md`](0000-team-sync.md). Product boundaries live in [`docs/README.md`](../README.md), [`docs/architecture.md`](../architecture.md), [`docs/agents.md`](../agents.md), and [`docs/critical-flows.md`](../critical-flows.md).

The implementation must keep domain logic independent of Discord, Postgres, and LLM providers. Five developers will work in parallel on vertical slices; a single folder convention reduces coupling and review friction.

## Decision

Adopt a hexagonal (ports-and-adapters) layout under `src/discord_bot/`:

```text
src/discord_bot/
  domain/
    models.py           # entities, value objects (SubjectId, TurnContext, AgentResult, ...)
    ports/              # all interfaces application depends on
  application/
    pipeline/           # turn orchestration (e.g. student_turn)
    agents/               # A1–A6 as concrete services (no per-agent ports in domain)
  adapters/
    discord/              # inbound events + OutboundDispatcher (only Discord writer)
    persistence/          # SQLAlchemy, Alembic, store implementations
    llm/                  # LiteLLM implementation
  infrastructure/         # deterministic port implementations (safety, policy, routing)
```

Composition and the CLI entry point live in `discord_bot.main` (and root `main.py` shim).

### Ports and implementations

Every dependency `application` uses must be a **port in `domain/ports/`**. Outer layers implement those ports — `application` never imports `adapters` or `infrastructure` directly.

| Port kind | Defined in | Implemented in | Examples |
| --------- | ---------- | -------------- | -------- |
| I/O | `domain/ports/` | `adapters/` | `ConfigStore`, `LLMClient`, `OutboundDispatcher` |
| Deterministic rules | `domain/ports/` | `infrastructure/` | `SafetyClassifier`, `OutputPolicy`, `SubjectRouter` |

Agents (A1–A6) are **concrete classes** in `application/agents/`. They are not ports in `domain`. Add `Protocol`s in `application/` only when tests need swappable fakes.

### Component → folder map

| Architecture component | Folder | Notes |
| -------------------- | ------ | ----- |
| A1–A6 logical agents | `application/agents/` | Concrete services; depend on `domain` ports only |
| Turn orchestration | `application/pipeline/` | Mirrors flows in `critical-flows.md` (e.g. `student_turn`) |
| Shared types | `domain/models.py` | `subject_id`, `origin_visibility`, `AgentResult`, etc. |
| All ports | `domain/ports/` | Stores, LLM, safety, policy, routing, dispatcher |
| `AuthRoleCheck`, gateway ingress | `adapters/discord/` | Discord SDK inbound |
| `OutboundDispatcher` | `adapters/discord/` | **Only** component that calls Discord write APIs |
| KB / Config / Memory / Feedback / Crisis stores | `domain/ports/` → `adapters/persistence/` | Migrations under `adapters/persistence/` |
| LiteLLM integration | `domain/ports/` → `adapters/llm/` | Model IDs from env aliases only |
| `SubjectRouter`, `InputExtractor` | `domain/ports/` → `infrastructure/` | Deterministic routing |
| `SafetyClassifier` | `domain/ports/` → `infrastructure/` | Fail-closed on outage; may call `LLMClient` port |
| `OutputPolicy`, `MemoryStore` orchestration | `domain/ports/` → `infrastructure/` | Privacy and pedagogical limits |
| `Scheduler`, `CrisisEscalationProtocol` | `domain/ports/` → `infrastructure/` | Scheduling and crisis protocol |
| Alembic revisions | `adapters/persistence/alembic/` | Not at repo root |

### Dependency rules

1. **`domain`** must not import from `application`, `adapters`, or `infrastructure`.
2. **`application`** may import `domain` only (plus stdlib). No `discord`, `sqlalchemy`, `litellm`, or `infrastructure` imports.
3. **`adapters`** may import `domain` only. They implement I/O ports (Discord, Postgres, LiteLLM).
4. **`infrastructure`** may import `domain` only. It implements deterministic ports (safety, policy, routing). It must **not** import `application`.
5. **`main`** (composition root) may import all layers to wire port implementations into use cases.
6. **Agents never write to Discord directly.** All publishes go through the `OutboundDispatcher` port, implemented in `adapters/discord/`.
7. **LiteLLM model names** come from `LITELLM_MODEL_DEFAULT` / `LITELLM_MODEL_REVIEW` — never hard-coded in agent logic.
8. **Store isolation:** data partitioned by `subject_id`; memory by `user_id + subject_id` (see product invariants in `docs/README.md`).

```mermaid
flowchart LR
  mainEntry["main / composition"] --> discordAdapter["adapters.discord"]
  mainEntry --> persistenceAdapter["adapters.persistence"]
  mainEntry --> llmAdapter["adapters.llm"]
  mainEntry --> infrastructure["infrastructure"]
  discordAdapter --> application["application"]
  application --> domainPorts["domain ports"]
  persistenceAdapter --> domainPorts
  llmAdapter --> domainPorts
  infrastructure --> domainPorts
```

### SOLID / hexagonal conventions for this repo

- **Single responsibility:** one port per store or external system; one adapter per technology; one infrastructure module per deterministic port.
- **Open/closed:** extend behavior via new use cases or port implementations, not by editing domain models for SDK details.
- **Liskov:** port implementations must honor contracts (e.g. fail-closed semantics for safety paths).
- **Interface segregation:** small ports (read Config, write KB) rather than one god repository.
- **Dependency inversion:** `application` depends on `domain` ports; `adapters` and `infrastructure` implement those ports inward.

## Consequences

**Positive**

- Parallel work on agents, stores, and Discord wiring with clear boundaries.
- Tests can target `domain` and `application` with fakes; no Discord token required for unit tests.
- Stack choices from ADR-0000 map cleanly to adapter folders.

**Negative / trade-offs**

- More folders than a flat script; new contributors must read this ADR once.
- Composition root (`main`) will grow as wiring accumulates — keep it thin and push logic into layers.

## References

- [`docs/architecture.md`](../architecture.md)
- [`docs/agents.md`](../agents.md)
- [`docs/critical-flows.md`](../critical-flows.md)
- [`0000-team-sync.md`](0000-team-sync.md)
