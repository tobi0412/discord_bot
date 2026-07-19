# Boundary audit

Run after the slice is green. Each item is pass/fail — fix or get explicit user agreement to defer. Layer model: [ADR-0001](docs/adr/0001-hexagonal-layout.md) as amended by [ADR-0004](docs/adr/0004-langgraph-and-tool-calling.md).

## Dependency inversion

| # | Check |
| - | ----- |
| 1 | `domain/` imports only stdlib |
| 2 | `application/` imports only `domain` + stdlib — no SDKs (incl. `langgraph`/`langchain`), no `graph`/`infrastructure`/`adapters` |
| 3 | `infrastructure/` imports only `domain` + stdlib — **framework-free** (no `langgraph`/`langchain`), never `application`/`graph`/`adapters` |
| 4 | `graph/` imports only `langgraph`/`langchain` (+`langchain_openai`), `domain`, `application`, stdlib — never `adapters`, never direct `discord`/`sqlalchemy`/`litellm` |
| 5 | `adapters/` imports only `domain` (+ I/O SDKs incl. `langchain_openai` for model/embedding ports) — never `application`/`infrastructure`/`graph`/`langgraph`/`langchain` core |
| 6 | Only `main` imports across layers to wire ports, build the checkpointer/store, and compile the graph |
| 7 | No node/subgraph calls Discord write APIs — publishing flows only through the terminal `OutboundDispatcher` node |
| 8 | `graph/` uses `infrastructure/` rules via injected `domain` ports, not by importing `infrastructure/` |

## Forbidden imports in inner layers

In `domain/`, `application/`, and `infrastructure/`, zero imports of any SDK or outer layer:

- `discord`
- `sqlalchemy`
- `litellm`
- `langgraph` / `langchain` (these belong to `graph/` only)
- `discord_bot.graph`
- `discord_bot.adapters`

```bash
rg "^(from|import) (discord|sqlalchemy|litellm|langgraph|langchain|discord_bot\.(graph|adapters))" \
  src/discord_bot/domain src/discord_bot/application src/discord_bot/infrastructure
```

Expect no matches.

In `graph/`, `langgraph`/`langchain` are allowed, but I/O SDKs and `adapters` are not:

```bash
rg "^(from|import) (discord|sqlalchemy|litellm|discord_bot\.adapters)" src/discord_bot/graph
```

Expect no matches. (Model access is `init_chat_model` at the LiteLLM proxy — never a direct `litellm` import. Concrete `PostgresSaver`/`PostgresStore` are constructed in `main`, not `graph/`.)

## SOLID (this repo)

| Principle | What to verify |
| --------- | -------------- |
| **S**ingle responsibility | One port per store/system; one adapter per technology; one infrastructure module per deterministic rule; one node/subgraph per agent concern |
| **O**pen/closed | New behavior via new use cases, ports, or graph nodes — domain models not edited for SDK details |
| **L**iskov | Fakes and real adapters honor the same port contract (especially fail-closed safety semantics) |
| **I**nterface segregation | Ports and tool schemas are small and purpose-specific — split before either becomes a grab-bag |
| **D**ependency inversion | `application`/`graph` depend on abstractions in `domain/ports/`; concrete I/O and rules sit at the edge or in `main` |

## Placement

| Component | Implement in |
| --------- | ------------ |
| Discord ingress / `OutboundDispatcher` | `adapters/discord/` |
| Postgres stores, Alembic | `adapters/persistence/` |
| Chat model access (`init_chat_model` at the LiteLLM proxy) | `graph/` (model init) — no `LLMClient` port |
| Checkpointer / `Store` construction | `main/` (built there, injected at `.compile()`) |
| Agent nodes/subgraphs (A1–A6), tools, edges, turn-graph, state schema | `graph/` |
| `SafetyClassifier`, `OutputPolicy`, `SubjectRouter`, crisis protocol, schedulers | `infrastructure/` (framework-free) |
| SDK-free use-cases (`kb_indexing`, `subject_provisioning`, `feedback_digest`) | `application/` |
| Pure port-free rules (`kb_chunking`, prompt-area assembly, fail-closed reply constructors) | `domain/` |

When unsure, follow the component → folder table in [ADR-0004 §3](docs/adr/0004-langgraph-and-tool-calling.md) (which supersedes the ADR-0001 sketch).

## Tests

| # | Check |
| - | ----- |
| 9 | Unit tests run without Discord token or live external services |
| 10 | Tests assert behavior through public interfaces, not implementation hooks |
| 11 | **Core-slice** fakes implement domain ports — tests do not import adapter modules |
| 12 | **Graph-slice** tests use `InMemorySaver` + a fake chat model — real Postgres/LangSmith stay behind the `integration` marker |
| 13 | Safety, policy, dispatch, subject isolation, and DM-origin privacy are covered by **pure/deterministic** unit tests — no LangGraph machinery |
