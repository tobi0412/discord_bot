# Boundary audit

Run after the slice is green. Each item is pass/fail — fix or get explicit user agreement to defer.

## Dependency inversion

| # | Check |
| - | ----- |
| 1 | `domain/` imports only stdlib |
| 2 | `application/` imports only `domain` + stdlib |
| 3 | `adapters/` imports only `domain` |
| 4 | `infrastructure/` imports only `domain` — never `application` |
| 5 | Only `main` imports across layers to wire ports |
| 6 | No agent or pipeline code calls Discord write APIs — publishes go through `OutboundDispatcher` port |

## Forbidden imports in inner layers

In `domain/` and `application/`, zero imports of:

- `discord`
- `sqlalchemy`
- `litellm`
- `discord_bot.adapters`
- `discord_bot.infrastructure`

> **ADR-0004 exception:** once `application/` becomes `graph/`, the `graph/` layer **may** import `langgraph`/`langchain` (rule #2 repealed for those libs only). `litellm` moves behind the university's LiteLLM proxy — the graph reaches it via `ChatOpenAI`/`init_chat_model`, never a direct `litellm` import. The retained **domain core** stays clean of all SDKs; scope the scan below to it, not to `graph/`.

Quick scan:

```bash
rg "^(from|import) (discord|sqlalchemy|litellm|discord_bot\.(adapters|infrastructure))" src/discord_bot/domain src/discord_bot/application
```

Expect no matches.

## SOLID (this repo)

| Principle | What to verify |
| --------- | -------------- |
| **S**ingle responsibility | One port per store/system; one adapter module per technology; one infrastructure module per deterministic port |
| **O**pen/closed | New behavior via new use cases or port implementations — domain models not edited for SDK details |
| **L**iskov | Fakes and real adapters honor the same port contract (especially fail-closed safety semantics) |
| **I**nterface segregation | Ports are small and purpose-specific — split before a port becomes a grab-bag |
| **D**ependency inversion | `application` depends on abstractions in `domain/ports/`; concrete I/O and rules sit at the edge |

## Placement

| Port kind | Implement in |
| --------- | ------------ |
| Discord ingress / `OutboundDispatcher` | `adapters/discord/` |
| Postgres stores, Alembic | `adapters/persistence/` |
| `LLMClient` | `adapters/llm/` |
| `SafetyClassifier`, `OutputPolicy`, `SubjectRouter`, schedulers | `infrastructure/` |

When unsure, follow the component → folder table in [ADR-0001](docs/adr/0001-hexagonal-layout.md).

## Tests

| # | Check |
| - | ----- |
| 7 | Unit tests run without Discord token or live external services |
| 8 | Tests assert behavior through public interfaces, not implementation hooks |
| 9 | Fakes implement domain ports — application tests do not import adapter modules |
