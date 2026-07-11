---
name: hexagonal-implementation
description: Vertical-slice implementation under ADR-0001 + ADR-0004. Use when building a feature, store, agent node/subgraph, tool, or adapter — pick the slice flavor (core vs graph), then port/state first, behavior tests with fakes or InMemorySaver, framework-free domain/application/infrastructure, LangGraph only in graph/, adapters at the edge.
---

# Hexagonal Implementation

Ship one **vertical slice** — a testable flow across layers, not a horizontal layer dump. Every artifact respects the layer boundaries in [ADR-0001](docs/adr/0001-hexagonal-layout.md) as amended by [ADR-0004](docs/adr/0004-langgraph-and-tool-calling.md), and [SOLID for this repo](docs/adr/0001-hexagonal-layout.md#solid--hexagonal-conventions-for-this-repo).

Read [`AGENTS.md`](AGENTS.md) required-read order when the slice touches product behavior. Use [`CONTEXT.md`](CONTEXT.md) for implementation vocabulary; product invariants live in [`docs/`](docs/) — **link, do not copy**.

For test philosophy and tracer-bullet pacing, run `/tdd` alongside this skill.

## The layer model (ADR-0004)

Six layers. The dependency order inward is `main → graph → {application, infrastructure} → domain`; `adapters → domain`; `main → adapters`.

| Layer | Holds | May import | Must NOT import |
| ----- | ----- | ---------- | --------------- |
| `domain/` | ports (contracts), models/value objects, **pure port-free rules** (e.g. `kb_chunking`, prompt-area assembly, fail-closed reply constructors) | stdlib | any SDK; `application`, `infrastructure`, `graph`, `adapters` |
| `application/` | SDK-free use-cases that orchestrate **domain ports** (`kb_indexing`, `subject_provisioning`, `feedback_digest`) | `domain`, stdlib | any SDK incl. `langgraph`/`langchain`; `graph`, `infrastructure`, `adapters` |
| `infrastructure/` | **framework-free** deterministic rule implementations (`SafetyClassifier`, `OutputPolicy`, `SubjectRouter`, crisis protocol, scheduler) | `domain`, stdlib | any SDK incl. `langgraph`/`langchain`; `application`, `graph`, `adapters` |
| **`graph/`** | the LangGraph StateGraph: parent turn-graph, per-agent nodes/subgraphs (A1–A6), edges, state schema, tool schemas, checkpointer/store wiring | `langgraph`, `langchain` (+`langchain_openai`), `domain`, `application`, stdlib | `adapters`; direct `discord`/`sqlalchemy`/`litellm`; concrete checkpointer/store construction (→ `main`) |
| `adapters/` | Discord I/O + `OutboundDispatcher`, persistence (SQLAlchemy/pgvector), embeddings | `domain`, I/O SDKs, stdlib | `application`, `infrastructure`, `graph` |
| `main/` | composition root: build checkpointer/store, compile the graph, inject `Runtime[Context]` | all layers | — |

Two rules that are easy to get wrong:

- **`graph/` reaches `infrastructure/` rules through injected `domain` ports, not by importing `infrastructure/`.** Safety/policy stay behind their ports (swappable, fakeable); `main/` injects the impls. The framework-free safety core never sees LangGraph.
- **`init_chat_model` replaces the retired `LLMClient` port.** Model IDs come from `LITELLM_MODEL_DEFAULT` / `LITELLM_MODEL_REVIEW` env aliases, pointed at the university LiteLLM proxy via `base_url` + key (from settings) — no hard-coded model names, no direct `litellm` import. Likewise `MemoryStore` → checkpointer + `Store`, `TraceRecorder` → LangSmith, Config-Update-Draft store → `interrupt()`/`Command(resume)`. **Do not extend the retired ports, and do not hide LangGraph behind a new orchestration/LLM port** — ADR-0004 rejects that; the graph *is* the deliverable.

## Pick the slice flavor first

Every slice is one of two flavors. It decides your "port/state first" step and your test harness.

- **Core slice** — `domain/` rules, `application/` use-cases, `infrastructure/` deterministic rules, or `adapters/` I/O. Stays framework-free (except the SDK inside an adapter). Port-first, fakes, pure unit tests.
- **Graph slice** — a node or subgraph in `graph/` (an agent, a tool loop, the parent turn-graph, checkpointer/store wiring). LangGraph-native. `InMemorySaver` + a fake chat model; real Postgres/LangSmith behind the `integration` marker.

A slice may touch both (e.g. a new agent node that leans on a new domain rule) — build the core piece first so the graph piece can test against it.

## 1. Name the slice

Pick one deliverable that crosses layers and can be demonstrated with tests — e.g. one store port + persistence adapter; one `application/` use-case; one agent node/subgraph with a fake chat model.

**Completion:** slice stated in one sentence (flow + layers touched), **flavor named** (core / graph / both). User confirmed when scope is ambiguous.

## 2. Contract first

**Core slice — port first.** Define the port in `domain/ports/` before any implementation; add or extend types in `domain/models.py` when the contract needs shared vocabulary. One port per external system or deterministic concern (interface segregation). Signatures use domain types only — no SDK types leaking inward. Place the future implementation with ADR-0001's component → folder map (I/O → `adapters/`, deterministic rules → `infrastructure/`).

**Graph slice — state + tool schema first.** Define the slice's contribution to the graph state (`TypedDict` fields + reducers) and, for a tool-calling agent, the tool schema it binds. Do **not** define a port to wrap LangGraph. A per-agent subgraph gets its own `graph/agents/<agent>/` package; a plain node (A1 router, A4 prose, A5 single classify) is one file. Read-tools take only model-chosen args (`query`, `field`) — never `subject_id`/`user_id` (those ride `Runtime[Context]`).

**Completion:** the contract exists and is importable — port from `domain`, or the state/tool schema from `graph/` — and no implementation exists yet.

## 3. Behavior tests first

Exercise the slice through its **public surface**, asserting observable behavior (not call order or private methods). Tests must fail because behavior is missing, not because imports are wrong.

- **Core slice:** in-memory **fakes that implement the ports**. Fakes live in test code / `tests/` helpers, never in production layers.
- **Graph slice:** compile the node/subgraph with **`InMemorySaver`** and a **fake chat model** (scripted tool calls / messages). No live model, no real Postgres, no LangSmith. Assert the emitted state / candidate reply / tool-call sequence.

**Completion:** at least one behavior test exists and fails for the right reason; it runs under `uv run pytest -m "not integration"` with no Discord token, database, or live LLM.

## 4. Implement inward

Implement against the layer model above.

- **Core slice:** `domain/` rules import stdlib only; `application/` use-cases import `domain` only. Zero SDK imports in either — including no `langgraph`/`langchain`.
- **Graph slice:** build the node/subgraph in `graph/`, importing `langgraph`/`langchain` freely. Depend on `domain` ports for stores/safety/policy and on `application/` use-cases where one exists; get infra rules via injected ports. The terminal `safety → policy → dispatch` chain and the sole `OutboundDispatcher` node live in the **parent** turn-graph — agent subgraphs return candidate replies, they never publish.

**Completion:** behavior tests pass; `domain`/`application`/`infrastructure` contain zero SDK imports; `graph/` contains no `adapters`/`discord`/`sqlalchemy`/`litellm` imports.

## 5. Edge: adapters and (framework-free) infrastructure

Implement port(s) in the correct outer folder:

- `adapters/discord/`, `adapters/persistence/` — I/O ports. `OutboundDispatcher` in `adapters/discord/` remains the **only** Discord writer.
- `infrastructure/` — deterministic **rule** implementations (`SafetyClassifier`, `OutputPolicy`, `SubjectRouter`, crisis protocol, scheduler), kept **free of `langgraph`/`langchain`**. When a rule needs a model, the graph node does the model I/O and hands the raw output to a pure `infrastructure/` function that maps it → the decision (e.g. `CrisisLevel`).

Outer layers import `domain` only. Concrete `PostgresSaver`/`PostgresStore` are **not** built here — they are `main/`'s job.

**Completion:** implementations satisfy their contracts; Liskov semantics honored (fail-closed on safety paths); no `application`/`infrastructure` → SDK imports; no `graph` → `adapters` imports.

## 6. Wire in the composition root

Register implementations in `discord_bot.main` (or the root `main.py` shim). For a graph slice this is also where you **build the checkpointer/store, compile the graph, and inject `Runtime[Context]`** (subject/user, resolved by the composition root — never model-supplied). Keep `main` thin — wiring only.

**Completion:** slice is reachable end-to-end through composition; no business logic migrated into `main`.

## 7. Boundary audit

Run every check in [BOUNDARIES.md](BOUNDARIES.md).

**Completion:** every rule accounted for; violations fixed or explicitly deferred with user agreement.

## 8. Invariant checklist

When the slice touches **safety, privacy, routing, memory, Discord output, feedback, or crisis paths**, state in the PR (or session summary) which invariants you considered. Definitions: [`docs/README.md#non-negotiable-invariants`](docs/README.md#non-negotiable-invariants). ADR-0004 preserves every one of these (§5).

- [ ] `subject_id` isolation preserved (Store namespace + `Runtime[Context]`, never model-supplied)
- [ ] `user_id + subject_id` memory isolation preserved (checkpointer thread + Store namespace)
- [ ] No DM-origin content leaked to public channels
- [ ] No direct Discord writes outside the terminal `OutboundDispatcher` node
- [ ] `OutputPolicy` / `SafetyClassifier` fail-closed behavior respected — node failure routes to the fail-closed terminal, never raises through the graph
- [ ] No complete evaluable solutions or official grading behavior introduced
- [ ] Crisis paths kept separate from tutoring, feedback, and analytics
- [ ] No tool writes to Discord or Config — tools are read/classify only

**Completion:** every applicable box checked or explicitly N/A with reason.

## Ship gate

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -m "not integration"
```

**Completion:** all commands pass.

## 9. Review and simplify

Polish the slice after the ship gate — standards pass, then clarity without behavior change.

1. **Discover** — find what this environment offers for **code review** and **simplification**: repo skill/command dirs, agent config, user rules, subagents, or similar. Match on purpose, not a fixed name or tool.
2. **Propose** — tell the user what you found (or that nothing is configured) and offer to run review then simplifier on this slice (changed files or branch diff). If they name a workflow, use that instead.
3. **Run** — on user go-ahead, or when they ask you to proceed on your own: review first, then simplifier. With no configured workflow, do an equivalent pass inline. Scope fixes to the slice; defer or ask when a finding is out of scope.

**Completion:** user explicitly declines; or review and simplifier each completed (configured or inline); or neither is available and user acknowledges before handoff/PR.
