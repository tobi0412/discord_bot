# ADR-0004: LangGraph as the orchestration backbone, with native tool-calling for all agents

**Status:** Proposed
**Date:** 2026-07-11
**Deciders:** Team
**Amends:** [ADR-0001](0001-hexagonal-layout.md) dependency rule #2; [ADR-0000](0000-team-sync.md) LLM integration

## Context

Two forces converge on the same decision:

1. **The course requires and grades a LangGraph graph and LangSmith traces.** A
   justified alternative would cost marks.
2. **The team values reducing project complexity.**

Meanwhile the agent stack is missing two capabilities and carrying a lot of
hand-rolled infrastructure that a framework would provide:

- **No agent uses native tool-calling.** Five of the six agents coerce the model
  into a free-text JSON blob and parse it by hand; the sixth only generates prose.
  The `LLMClient` port has no notion of tools (`domain/ports/llm_client.py`).
- **Orchestration, persistence, and observability are all hand-rolled.** Routing is
  `route_agent_turn` + `agent_routing.py` + `asyncio.gather`; session/long-term
  memory is a custom `MemoryStore`; the `/actualizar-catedra` confirm flow is a
  custom 24h draft store; traces are a custom JSONL recorder (#103) — each behind
  its own port + adapter + fake.

The repo maintains all of this _behind_ the strict ports-and-adapters layout of
[ADR-0001](0001-hexagonal-layout.md), whose dependency rule #2 forbids SDK imports
in `application` — and by the same reasoning `langgraph`/`langchain`. With LangGraph
now a graded requirement and simplicity a stated goal, the question is no longer
_whether_ to adopt it, but _how much hand-rolled infrastructure it lets us delete_.

## Where every agent stands today

| Agent              | LLM call                          | Today's shape                                                                                                                         | Failure mode                                                          | Tool-calling opportunity                                                                                             |
| ------------------ | --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| **A1** Coordinator | `route_targets`, `subject_choice` | `json.loads` of `{"targets":[…]}` / `{"subject_id":…}` (`a1_coordinator.py:160,186`)                                                  | malformed JSON → silent `set()` / `None`; classification lost         | forced `route_to_specialists(targets[])` + `choose_subject(subject_id)` with an **enum of the real candidate ids**   |
| **A2** Tutor       | `tutor_answer`                    | always one vector search _then_ `{"handoff","body","used","topic"}` (`a2_tutor.py:111,211`)                                           | prose around JSON → whole completion treated as body                  | `search_kb(query,k)` tool → **model decides whether/how many times to retrieve** (multi-hop); structured final reply |
| **A3** Admin       | `admin_classification`            | `json.loads` → **one** category, then a deterministic single-field read (`a3_admin.py:155`)                                           | mixed admin question ("parcial _y_ modalidad") collapses to one field | `get_config_field(field)` tool → model reads **several** fields and composes one grounded answer                     |
| **A4** Follow-up   | `follow_up_draft`                 | plain prose, no JSON (`a4_follow_up.py:145`)                                                                                          | falls back to template — already safe                                 | **low value**; stays a plain node                                                                                    |
| **A5** Feedback    | `feedback_classification`         | `json.loads` of `{"axis","hostile"}` (`a5_feedback.py:111`)                                                                           | malformed → `(None, False)`, feedback silently mis-binned             | forced `classify_feedback(axis, hostile)` with enum axis                                                             |
| **A6** Curator     | `config_update_extraction`        | heaviest hand-validation in the repo: `_parse_extraction` → `_parse_extraction_item` → `_parse_field_value` (`a6_curator.py:309‑370`) | any shape drift → `()` → "no confirmable fields"                      | `propose_config_fields(fields[])` with a typed schema; the verbatim-`source_fragment` check stays in domain code     |

The through-line: the manual-JSON pattern is duplicated five times, each with its
own silent-failure default. Native tool-calling replaces all five with one uniform,
schema-validated path — and for A2, A3, and A6 it also unlocks a capability the
fixed pattern cannot express (adaptive retrieval, multi-field admin answers, typed
extraction). Under this ADR, that path is LangGraph's `ToolNode`/`bind_tools`, not a
bespoke loop.

## What LangGraph gives out of the box (verified against current docs)

| Capability                      | LangGraph primitive                                                                                                                                    | Hand-rolled code it replaces here                                               |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------- |
| Graph + typed state             | `StateGraph`, `TypedDict` state, `Annotated[…, operator.add]` reducers, `MessagesState`                                                                | `route_agent_turn`, `agent_routing.py`, the `asyncio.gather` fan-out            |
| Session / short-term memory     | Checkpointer (`PostgresSaver` / `AsyncPostgresSaver`), thread-scoped by `thread_id`; time-travel, fault tolerance                                      | `MemoryStore` STM persistence (`active_specialist`, `last_turn_at`, confidence) |
| Long-term / cross-thread memory | Store (`PostgresStore`) — namespaced `put`/`search`, optional semantic search                                                                          | LTM + preferences persistence                                                   |
| Durable human-in-the-loop       | `interrupt()` + `Command(resume=…)`; pause/resume survives process restarts via the checkpointer; approve / edit / reject                              | Config Update Draft Store + A6's 24h field-by-field confirm flow                |
| Tool calling                    | `model.bind_tools([…])`, prebuilt `ToolNode` (parallel exec, error handling, state injection), `create_react_agent`, conditional edges on `tool_calls` | the five `json.loads` blobs above; no bespoke tool loop needed                  |
| Streaming                       | `stream_mode="messages"` (token-by-token), state updates, `custom` (any non-LangChain LLM)                                                             | _(new capability)_                                                              |
| Observability                   | LangSmith tracing — env-configured, near-zero code                                                                                                     | JSONL `TraceRecorder` (#103) + observability port and fakes                     |
| Model init                      | `init_chat_model("provider:model")`                                                                                                                    | `LLMClient` port + `adapters/llm/litellm_client.py` (see §4)                    |

The overlap is near one-to-one. Running both stacks side by side would _add_
complexity; the point of adopting LangGraph is to **delete the duplicates**.

## Decision

Adopt LangGraph as the **orchestration + persistence + observability backbone** and
collapse the hand-rolled equivalents onto it. Retain a **thin domain core** only for
the non-negotiable safety / privacy / isolation invariants and the Discord/DB edges
LangGraph does not cover.

### 1. LangGraph owns orchestration, persistence, tools, and (via LangSmith) tracing

- **Orchestration.** The turn becomes a `StateGraph`: A1 is a supervisor node with
  conditional edges to A2/A3/A5 worker nodes; the mixed-intent fan-out is parallel
  edges, not `asyncio.gather`. `application/pipeline/` collapses into the graph
  definition.
- **Tools.** Each agent's tools from the table above become `bind_tools` + `ToolNode`
  - conditional edges — one uniform, schema-validated path replacing all five
    hand-parsed blobs. A2's adaptive multi-hop retrieval, A3's multi-field admin
    answers, and A6's typed extraction fall out for free. **A4 stays a plain node**
    (prose, already fails closed to a template).
- **Session state.** A checkpointer (`PostgresSaver`) holds thread-scoped state,
  keyed `thread_id = f"{user_id}:{subject_id}:{session}"`. The 30-minute inactivity
  **session-close policy stays our logic** — we decide when a new `thread_id`
  starts; LangGraph only persists the state.
- **Long-term memory.** A `PostgresStore` holds LTM and preferences, namespaced
  `(subject_id, user_id)`.
- **A6 confirmation.** The `/actualizar-catedra` draft → 24h → field-by-field
  confirm → publish flow becomes `interrupt()` / `Command(resume=…)` on a
  checkpointed graph. The Config Update Draft Store retires.
- **Observability.** LangSmith replaces the JSONL recorder. `NoopTraceRecorder`
  stays for tests / disabled tracing.

### 2. A thin domain core still owns the invariants (do NOT hand these to the graph)

| Retained                                            | Why it stays explicit and hand-owned                                                                                                                   |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `SafetyClassifier` logic                            | Fail-closed crisis classification is a domain rule. Runs _as a graph node_ but the classification stays pure and unit-tested.                          |
| `OutputPolicy`                                      | Privacy / DM-origin blocking / `assistance_mode` / pedagogical limits — deterministic and safety-critical. A node calls it; it is not the model's job. |
| `OutboundDispatcher` (adapter)                      | Sole Discord writer. The graph publishes **only** through a terminal dispatch node.                                                                    |
| `SubjectRouter`, `AuthRoleCheck`, subject isolation | `subject_id` resolution and partitioning is a hard invariant, injected via `Runtime[Context]` — never supplied by the model.                           |
| `CrisisEscalationProtocol`, `CrisisCaseStore`       | Crisis is separate from tutoring, with restricted audit.                                                                                               |
| Discord adapter (`discord.py`)                      | LangGraph does no Discord I/O.                                                                                                                         |
| KB Store + pgvector index (A2 retrieval)            | [ADR-0003](0003-vectorstore-pgvector.md) is unaffected: canonical text + vector index stay adapter concerns.                                           |

### 3. Layout after the change

```text
src/discord_bot/
  domain/            # invariants only: safety rules, output policy, subject/privacy
                     #   isolation, crisis protocol, value objects. NO orchestration.
  graph/             # the LangGraph StateGraph: nodes (A1–A6), edges, state schema,
                     #   tool definitions, checkpointer + store wiring. (was application/)
  adapters/          # discord.py I/O, OutboundDispatcher, KB/pgvector, crisis store
  main/              # composition root: build the graph, inject Runtime[Context]
```

`application/` (which the old rule #2 protected) is replaced by `graph/`, which
_does_ import `langgraph`/`langchain` by design.

### 4. Model layer — the one real trade-off

Idiomatic LangGraph tool-calling wants a LangChain chat model (`bind_tools`,
`ToolNode`). Our LiteLLM adapter existed for provider-swap via alias
([ADR-0000](0000-team-sync.md)).

- **Recommended:** `init_chat_model(...)` with the model id read from the existing
  `LITELLM_MODEL_DEFAULT` / `LITELLM_MODEL_REVIEW` env aliases. Keeps "model via env
  alias" and gains native tool-calling. Minor format adaptation: LiteLLM's
  `openai/gpt-4o-mini` becomes `init_chat_model`'s `provider:model` form (or the
  `model_provider=` arg).
- **Fallback:** `ChatLiteLLM` to keep LiteLLM's broader provider routing behind a
  LangChain interface — verify its tool-calling support before committing.

This is the single place ADR-0000's LiteLLM choice is relaxed, and the primary open
risk to confirm during migration step 1.

### 5. Invariants preserved — explicitly

- **No agent writes to Discord.** Publishing flows only through the terminal
  `OutboundDispatcher` node. Tools are read/classify only — none writes to Discord or
  Config, so a hallucinated tool call cannot bypass `OutputPolicy` or the teacher
  confirmation step.
- **Fail closed.** Failure of the safety, policy, or dispatch node routes to a
  terminal "no substantive publish" state; crisis support still publishes on the
  safety branch. LangGraph's retry/error behavior must **not** bypass this — nodes
  catch and route to the fail-closed terminal rather than raising through the graph.
- **Subject isolation.** `subject_id` / `user_id` come from `Runtime[Context]`,
  injected by the composition root from the resolved turn context; the Store
  namespace is `(subject_id, user_id)`; the model never supplies either. Read-tools
  (`search_kb`, `get_config_field`) take only model-chosen args like `query`/`field`.
- **DM-origin privacy.** The `OutputPolicy` node blocks DM-origin content in public
  output; Store entries keep `origin_visibility`.
- **Crisis priority.** Safety runs as a parallel branch/node that can force the
  fail-closed terminal and trigger escalation independently of agent nodes.

### 6. Migration order (each step behavior-preserving and independently shippable)

1. Add `langgraph`, `langgraph-checkpoint-postgres`, `langsmith` deps; wire LangSmith
   env tracing; set up `PostgresSaver` / `PostgresStore`. Decide §4.
2. Repeal ADR-0001 rule #2 for `langgraph`/`langchain` (this ADR); rename
   `application/` → `graph/`.
3. Move A1 routing + fan-out into a `StateGraph` (supervisor + worker nodes); delete
   `route_agent_turn`, `agent_routing.py`, the `asyncio.gather` fork.
4. Replace per-agent JSON parsing with `bind_tools` / `ToolNode`, in the order
   A5/A1 (pure classification) → A3/A6 (`get_config_field` / typed extraction) → A2
   (multi-hop `search_kb`, the only real behavior change). A4 stays a plain node.
5. Move STM → checkpointer, LTM → Store; retire `MemoryStore` persistence adapters
   (keep visibility/retention _policy_ as domain logic).
6. Rebuild A6's confirm flow on `interrupt()` / `Command(resume)`; retire the Config
   Update Draft Store.
7. Swap the JSONL `TraceRecorder` for LangSmith; keep `NoopTraceRecorder` for tests.
8. Migrate the safety / policy / dispatch nodes **last** and review them hardest.

## Considered alternatives

- **Keep hexagonal, add LangGraph behind an orchestration port** (SDK hidden from
  `application`). Rejected: hides the very graph the course grades, keeps both stacks
  alive, and _increases_ complexity — the opposite of the stated goal.
- **Adopt LangGraph but keep the hand-rolled persistence/observability.** Rejected:
  pays the dependency cost without the simplification payoff.
- **Keep hand-rolled JSON parsing everywhere.** Rejected: five duplicated
  silent-failure defaults, and it cannot express adaptive retrieval, multi-field
  admin answers, or typed extraction.
- **One provider's function-calling API in the adapter.** Rejected: violates
  ADR-0000's provider-via-alias rule; LangChain/LiteLLM normalizes tools across
  providers.
- **A tool-per-agent for Discord writes / config writes.** Rejected outright: would
  let a model bypass `OutboundDispatcher`, `OutputPolicy`, and the teacher
  confirmation step — a direct invariant violation.
- **Go full LangChain** (all agents as `create_react_agent`, LCEL chains). Rejected
  for now: larger rewrite, and our agents carry bespoke guardrails that map more
  clearly to explicit nodes than to a generic ReAct agent. Revisit per agent.

## Consequences

**Positive**

- One orchestration/persistence/observability stack instead of two; a large net
  deletion of custom infrastructure, ports, and fakes.
- The graded artifacts — a real LangGraph graph and LangSmith traces — fall out of
  the architecture instead of being bolted on.
- One uniform, schema-validated tool path replaces five hand-parsed ones; A2 gains
  free multi-hop retrieval, A3 answers mixed admin questions, A6's heaviest parser
  shrinks to a typed schema.
- Durable `interrupt`/`resume` replaces the fragile 24h draft store; streaming
  becomes available.

**Negative / trade-offs**

- `graph/` (formerly `application/`) now depends on `langgraph`/`langchain`
  (ADR-0001 rule #2 repealed for these libraries).
- Testability shifts from pure fakes toward `InMemorySaver` + node-level tests; the
  no-live-services unit-test guarantee weakens at the graph edge.
- Provider-agnosticism weakens (§4).
- A heavy dependency now sits on the safety-critical turn path. Mitigated by keeping
  safety / policy / dispatch as explicit, hard-reviewed nodes and by the fail-closed
  routing rule in §5 — the team must understand LangGraph's execution and retry
  semantics well enough to guarantee it.

## References

- [`0000-team-sync.md`](0000-team-sync.md) — LiteLLM + provider aliases (amended §4)
- [`0001-hexagonal-layout.md`](0001-hexagonal-layout.md) — dependency rule #2 (amended)
- [`0002-async-first-ports.md`](0002-async-first-ports.md) — async holds; LangGraph is async-native
- [`0003-vectorstore-pgvector.md`](0003-vectorstore-pgvector.md) — KB retrieval unaffected
- [`docs/agents.md`](../agents.md), [`docs/critical-flows.md`](../critical-flows.md), [`docs/README.md`](../README.md)
- LangGraph docs: persistence, interrupts, streaming, `add-memory` (checkpointer + store)
