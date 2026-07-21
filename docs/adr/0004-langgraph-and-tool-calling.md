# ADR-0004: LangGraph as the orchestration backbone, with native tool-calling for all agents

**Status:** Accepted
**Date:** 2026-07-11
**Deciders:** Team
**Amends:** [ADR-0001](0001-hexagonal-layout.md) dependency rule #2; [ADR-0000](0000-team-sync.md) LLM integration

> This ADR consolidates the design decisions charted on wayfinder map
> [#110](https://github.com/lgonzalezrouco/discord_bot/issues/110) — issues
> [#111](https://github.com/lgonzalezrouco/discord_bot/issues/111)–[#117](https://github.com/lgonzalezrouco/discord_bot/issues/117),
> [#120](https://github.com/lgonzalezrouco/discord_bot/issues/120), and
> [#122](https://github.com/lgonzalezrouco/discord_bot/issues/122). Each §6 step
> is an independently-shippable migration slice; the linked tickets hold the full
> per-step detail. This ADR is the **spec** — execution is a downstream `/slice`
> per step, not part of this decision.
>
> **Per-agent graph amendment (2026-07-19).** Every logical agent A1–A6 owns a
> compiled `StateGraph` under `graph/agents/aN_<role>/`. In particular, A4 is a small
> scheduled graph, while the A2/A3 specialist graphs remain visible nested-agent
> boundaries rather than being collapsed into `turn_graph` callables. See
> [ticket #06](../tickets/06-per-agent-stategraphs.md).
>
> **A2 reasoning-pattern amendment (2026-07-19).** A2 moves from single-shot
> retrieval to **bounded ReAct** (≤3 `search_kb` rounds) plus one light reflection
> (citation ⊆ retrieved; at most one revise). See
> [ticket #18](../tickets/18-agent-reasoning-patterns.md) and
> [`docs/agents.md`](../agents.md#reasoning-patterns).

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

| Agent              | LLM call                          | Today's shape                                                                                                                         | Failure mode                                                          | Resolved tool-calling design (#113)                                                                                                                       |
| ------------------ | --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **A1** Coordinator | `route_targets`, `subject_choice` | `json.loads` of `{"targets":[…]}` / `{"subject_id":…}` (`a1_coordinator.py:160,186`)                                                  | malformed JSON → silent `set()` / `None`; classification lost         | forced structured output `route_to_specialists(targets[])` (empty = boundary) + `choose_subject(subject_id)` with a per-DM enum of the real candidate ids |
| **A2** Tutor       | `tutor_answer`                    | always one vector search _then_ `{"handoff","body","used","topic"}` (`a2_tutor.py:111,211`)                                           | prose around JSON → whole completion treated as body                  | executed `search_kb(query)` — **bounded ReAct** (≤3 rounds, `k=5`) → structured `TutorAnswerArguments` + one light reflection (citation ⊆ retrieved; at most one revise); see [ticket #18](../tickets/18-agent-reasoning-patterns.md) |
| **A3** Admin       | `admin_classification`            | `json.loads` → **one** category, then a deterministic single-field read (`a3_admin.py:155`)                                           | mixed admin question ("parcial _y_ modalidad") collapses to one field | executed `get_config_field(field)` read-loop (**multi-field**) + `defer_admin(reason)`; deterministic provenance kept                                     |
| **A4** Follow-up   | `follow_up_draft`                 | plain prose, no JSON (`a4_follow_up.py:145`)                                                                                          | falls back to template — already safe                                 | **no tool**; small scheduled `StateGraph` (`eligibility → draft → attach_opt_out → dispatch`) with template fallback                                      |
| **A5** Feedback    | `feedback_classification`         | `json.loads` of `{"axis","hostile"}` (`a5_feedback.py:111`)                                                                           | malformed → `(None, False)`, feedback silently mis-binned             | forced `classify_feedback(segments[{axis,body}], hostile)` with verbatim per-axis excerpts + empty segments for `not_feedback`                                                                 |
| **A6** Curator     | `config_update_extraction`        | heaviest hand-validation in the repo: `_parse_extraction` → `_parse_extraction_item` → `_parse_field_value` (`a6_curator.py:309‑370`) | any shape drift → `()` → "no confirmable fields"                      | forced `propose_config_fields(fields[])` — `field`-discriminated union; verbatim `source_fragment` check stays in domain                                  |

The through-line: the manual-JSON pattern is duplicated five times, each with its
own silent-failure default. Native tool-calling replaces all five with one uniform,
schema-validated path — and for A3 and A6 it also unlocks a capability the fixed
pattern cannot express (multi-field admin answers, typed extraction). A2 gains a
**model-formulated retrieval query**; the initial migration kept retrieval
**single-shot**, and [ticket #18](../tickets/18-agent-reasoning-patterns.md) later
adopts **bounded** multi-hop ReAct (≤3 `search_kb` rounds) plus one light
reflection — still hard-capped in the agent graph, not an open-ended planner.
Under this ADR, that path is LangGraph's `ToolNode`/`bind_tools`, not a bespoke loop.

**Two tool mechanisms (#113).** _Executed_ read-tools (`search_kb`, `get_config_field`)
run against a real domain port via `ToolNode`; _forced structured-output_ tools
(`route_to_specialists`, `choose_subject`, `classify_feedback`, `propose_config_fields`,
`tutor_answer`) are single forced calls whose arguments the node reads directly and
never executes. Every tool is read/classify/propose only — none writes to Discord or
Config. Abstention is a first-class value everywhere (A5 `not_feedback`, A1 empty
`targets`, A6 empty `fields`, A3 `defer_admin`), removing the JSON-parse-failure
defaults the migration exists to kill. Enums are sourced from `domain/models.py`;
A1's `choose_subject` enum is built per-DM from the Runtime-supplied candidate set.

## What LangGraph gives out of the box (verified against current docs)

| Capability                      | LangGraph primitive                                                                                                              | Hand-rolled code it replaces here                                               |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| Graph + typed state             | `StateGraph`, `TypedDict` state, `Annotated[…, reducer]` channels, `Send` fan-out                                                | `route_agent_turn`, `agent_routing.py`, the `asyncio.gather` fan-out            |
| Session / short-term memory     | Checkpointer (`PostgresSaver` / `AsyncPostgresSaver`), thread-scoped by `thread_id`; time-travel, fault tolerance                | `MemoryStore` STM persistence (`active_specialist`, `last_turn_at`, confidence) |
| Long-term / cross-thread memory | Store (`PostgresStore`) — namespaced `put`/`search`, TTL support, optional semantic search                                       | `SqlAlchemyLtmStore` + `ltm_facts` + `LtmStore` port                            |
| Durable human-in-the-loop       | `interrupt()` + `Command(resume=…)`; pause/resume survives process restarts via the checkpointer; approve / edit / reject        | Config Update Draft Store + A6's 24h field-by-field confirm flow                |
| Tool calling                    | `model.bind_tools([…])`, prebuilt `ToolNode` (parallel exec, error handling, state injection), conditional edges on `tool_calls` | the five `json.loads` blobs above; no bespoke tool loop needed                  |
| Streaming                       | `stream_mode="messages"` (token-by-token), state updates                                                                         | _(new capability — out of scope, see below)_                                    |
| Observability                   | LangSmith tracing — env-configured, auto-instrumented, zero code                                                                 | JSONL `TraceRecorder` (#103) + observability port and fakes                     |
| Model init                      | `init_chat_model("provider:model")` / `ChatOpenAI`                                                                               | `LLMClient` port + `adapters/llm/litellm_client.py` (see §4)                    |

The overlap is near one-to-one. Running both stacks side by side would _add_
complexity; the point of adopting LangGraph is to **delete the duplicates**.

## Decision

Adopt LangGraph as the **orchestration + persistence + observability backbone** and
collapse the hand-rolled equivalents onto it. Retain a **thin domain core** only for
the non-negotiable safety / privacy / isolation invariants and the Discord/DB edges
LangGraph does not cover.

### 1. LangGraph owns orchestration, persistence, tools, and (via LangSmith) tracing

**Top-level flows and independently scheduled components share one checkpointer +
store (#112).**

- **`turn_graph`** — the **student request→response path only**. Nodes and edges:
  `begin_turn` (scrub per-turn channels, leave STM channels) → `safety_node` ∥
  `a1_router` (parallel superstep, replacing `asyncio.gather`) → `gate` (join;
  reads `terminal_kind`) → `assistance_mode` → `Send` fan-out to the `a2`/`a3`/`a5`
  worker nodes → `worker_join` → a **guarded one-time reroute** (the direct-shortcut
  handoff) → `crisis_escalation` (always runs, no-ops unless crisis) → `policy`
  (`OutputPolicy` over the candidates) → **`dispatch` (the SOLE Discord writer)** →
  `update_session_state` (writes durable STM channels) → `END`. Every **hard** failure —
  an unavailable `SafetyClassifier` or any unforeseen node raise — converges on one
  `fail_closed` terminal via `terminal_kind` (#133): a uniform per-node guard catches every
  node's raise in-band and routes it there (catching in-band is what covers concurrently
  scheduled nodes — `safety_node ∥ a1_router`, parallel workers — that LangGraph's executor
  re-raises before any post-hoc `error_handler` could act); the terminal saves no STM and
  publishes a fixed non-LLM try-again line once (ticket 17).
  `TurnState` is a
  plain `TypedDict` with **durable STM channels** exempt from the `begin_turn` scrub
  vs **per-turn scratch** reset each message; the `executions` channel uses a
  reset-aware reducer. Student-turn agent graphs return _candidate_ replies only;
  none has a path to Discord. A4's separate scheduled graph reaches Discord only
  through its `dispatch` node and the injected `OutboundDispatcher`, preserving
  the sole-writer invariant.
- **A4 follow-up** — a small scheduled `StateGraph` in `graph/agents/a4_follow_up/` with
  `eligibility → draft → attach_opt_out → dispatch` (linear, stateless-per-cycle,
  no branch/interrupt/tool-calling). It drafts via `ChatOpenAI` directly (the
  `LLMClient` port retires for A4) with the template fallback as its fail-closed
  path; its pure eligibility predicates live in an SDK-free submodule alongside
  it (#120). The scheduler invokes this graph outside `turn_graph`.
- **A6 curator** — its own top-level **`StateGraph`** built on `interrupt()`/`Command(resume=…)`
  (the confirm loop, below).

**Per-agent graph convention (#06).** Each A1–A6 package owns a compiled graph
whose named nodes expose that agent's behavior for course review and LangSmith.
The `turn_graph` worker fan-out remains unchanged: A2, A3, and A5 facades invoke
their own graphs, but those graphs are not registered as LangGraph subgraphs
inside `turn_graph`. A1 routes through its own graph, A4 remains scheduler-driven,
and A6 remains the durable confirmation flow. Flattening A2/A3 into bare
`turn_graph` callables is explicitly rejected.

**Tools.** Each agent's tools become `bind_tools` + `ToolNode` + conditional edges —
one uniform, schema-validated path replacing all five hand-parsed blobs (see the
per-agent table and the two-mechanism note above). A3's multi-field admin answers and
A6's typed extraction fall out for free; A2 uses **bounded** ReAct retrieval (≤3
`search_kb` rounds) plus one reflection pass ([#18](../tickets/18-agent-reasoning-patterns.md)).
**A4 uses no tool.**

**Session state (STM).** A `PostgresSaver` checkpointer holds thread-scoped state,
keyed `thread_id = f"{user_id}:{subject_id}:{session_start_ts}"` (the session token is
the session-start timestamp — unique, monotonic, trace-readable, no counter read). The
**30-minute inactivity session-close policy stays our logic**: because
`last_turn_at` would live _inside_ the checkpoint keyed by the very `thread_id` we are
trying to compute, an **out-of-band session pointer** in the Store —
`("session", user_id, subject_id) → {session_token, last_turn_at, active_intent,
origin_visibility}`,
**no TTL** — is read _before_ invoke by a pure `SessionResolver` (reuse within 30 min,
else close). Thread selection, close-fact write, `delete_thread`, and pointer update
run in a **`main/` wrapper** around `graph.invoke`, **not** a graph node (#114).

**Long-term memory (LTM).** A `PostgresStore` holds LTM, namespaced
`("ltm", subject_id, user_id)` (subject-first after the reserved root so A4 can
prefix-search a subject without colliding with session or DM-binding namespaces), key
`session_closed_at`, value `{topic, session_closed_at, origin_visibility}` — topic
only, never raw content (#106). A4 reads `store.search(("ltm", subject_id))` and
applies the ISO-8601 recency cutoff in Python so the behavior is portable across
`InMemoryStore` and Postgres.

**DM subject binding.** A user-keyed Store entry
`("dm_binding", user_id) → {subject_id, expires_at}` uses an explicit 30-minute
deadline because `InMemoryStore` does not support native Store TTL. Reads treat an
expired entry as absent and delete it lazily; each resolved DM turn refreshes the
deadline. Only explicit DM activity writes the binding, replacing the open-STM scan
without letting incidental public activity choose a later DM subject.

**Retention sweep (#122).** Durable persistence means a student who never returns
leaves a checkpoint + pointer the lazy pre-turn close never reaches — and, because A4
now reads LTM close-facts, no close-fact means no follow-up. A dedicated
`RetentionSweepRunner` (port in `domain/ports/`, concrete wired by `main/`) runs as an
**A4 sibling** on the existing **hourly** scheduler, tick order **sweep → A4 → digest**.
It applies the _identical_ 30-min `SessionResolver` predicate to every session pointer
(`store.search(("session",))`) via a **shared `close_session` unit** used by both the
pre-turn wrapper and the sweep, ordered **fact → `delete_thread` → pointer** (pointer
deleted last = retry marker), topic-conditional, idempotent by `session_closed_at`. It
also force-expires `a6cfg:*` threads past their 24h deadline (below).

**A6 confirmation.** The `/actualizar-catedra` draft → 24h → field-by-field confirm →
publish flow becomes a **confirm loop** on `interrupt()`/`Command(resume=…)`: the
paused checkpoint _is_ the draft, per-field `status ∈ {pending, confirmed, stale}`, the
node re-enters `interrupt()` with the still-`pending` fields until none remain or the
guard fires. `thread_id = f"a6cfg:{subject_id}:{draft_id}"`; `draft_id` is minted at
the composition root before invoke. The **24h is our deterministic staleness check**
(`PostgresSaver` has no TTL knob): `created_at` stamped from the `Runtime` clock, a
resume-guard checks `now − created_at > 24h` each iteration → silent terminal, **no
refresh** on partial confirm. Lifecycle runs in the `main/` wrapper (`delete_thread` on
`completed`/`expired`/`no_fields`; re-pause on partial confirm and on
`ConfigStoreWriteUnavailable`). A minimal Store **draft-index**
`("a6_draft", subject_id, draft_id) → {created_at}` (written at creation, deleted on
every terminal) lets the sweep enumerate threads without cracking the checkpoint
schema. The Config Update Draft Store retires (#117).

**Observability.** LangSmith replaces the JSONL recorder as an **env-driven,
auto-instrumented** backend — LangGraph nodes and `init_chat_model` calls emit runs
automatically; **no injected port, no `.record()` calls**. Posture is **metadata-only
globally** (`LANGSMITH_HIDE_INPUTS=true` + `LANGSMITH_HIDE_OUTPUTS=true`): no
prompt/completion/node-state content egresses for anyone, so DM and crisis need no
carve-out and the egress invariant holds by construction. The whole hand-rolled trace
stack is deleted — `JsonlTraceRecorder`/`JsonlTraceReader`/`LoggingTraceRecorder`, the
`TraceRecorder` port + `TraceEvent`/`observe_async`/`trace_span` + `ObservedLLMClient`,
**and `NoopTraceRecorder`**. **"Disabled tracing" is `LANGSMITH_TRACING=false`, not a
class** (#115). Revisit scrubbed content traces only if metadata-only debugging proves
insufficient — that requires an explicit privacy review, not a standing refactor ticket.

### 2. A thin domain core still owns the invariants (do NOT hand these to the graph)

| Retained                                            | Why it stays explicit and hand-owned                                                                                                                   |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `SafetyClassifier` logic                            | Fail-closed crisis classification is a domain rule. Runs _as a graph node_ but the classification stays pure and unit-tested.                          |
| `OutputPolicy`                                      | Privacy / DM-origin blocking / `assistance_mode` / pedagogical limits — deterministic and safety-critical. A node calls it; it is not the model's job. |
| `OutboundDispatcher` (adapter)                      | Sole Discord writer. The graph publishes **only** through the terminal `dispatch` node.                                                                |
| `SubjectRouter`, `AuthRoleCheck`, subject isolation | `subject_id` resolution and partitioning is a hard invariant, injected via `Runtime[Context]` — never supplied by the model.                           |
| `CrisisEscalationProtocol`, `CrisisCaseStore`       | Crisis is separate from tutoring, with restricted audit.                                                                                               |
| Discord adapter (`discord.py`)                      | LangGraph does no Discord I/O.                                                                                                                         |
| KB Store + pgvector index (A2 retrieval)            | [ADR-0003](0003-vectorstore-pgvector.md) is unaffected: canonical text + vector index stay adapter concerns.                                           |

The core stays enforceable **by folder, not by vigilance**: `domain/`, `application/`,
and `infrastructure/` are all structurally forbidden from importing `langgraph`/`langchain`
(§3's dependency table). `graph/` reaches domain rules through injected `domain` ports,
never a direct `infrastructure/` import — the model does the I/O, the pure rule makes the
decision.

### 3. Layout after the change — six folders (#111)

`graph/` is a **new** layer carved out of `application/`. `application/` and
`infrastructure/` are **retained and stay SDK-free** — this supersedes the abbreviated
four-folder sketch this ADR originally carried. Six folders (not four) are deliberate:
import-linter enforces boundaries mechanically; `graph/` isolates the graded LangGraph
surface from SDK-free `application/` and `infrastructure/`; parallel slice ownership
stays reviewable.

```text
src/discord_bot/
  domain/           # ports (contracts) + models/value objects + PURE port-free rules
  application/      # SDK-free use-cases that orchestrate domain ports
  infrastructure/   # framework-free deterministic rule implementations
  graph/            # LangGraph StateGraphs — per-agent packages (A1-A6), turn edges,
                    #   state schemas, tools, checkpointer/store wiring. MAY import
                    #   langgraph/langchain. Agent facades invoke their own graphs;
                    #   turn_graph keeps worker nodes rather than nesting them.
  adapters/         # discord I/O + OutboundDispatcher, persistence (sqlalchemy/pgvector)
  main/             # composition root: build checkpointer/store, compile graph, inject Runtime[Context]
```

Dependency order inward: `main → graph → {application, infrastructure} → domain`;
`adapters → domain`; `main → adapters`.

| Layer             | May import                                                                       | Must NOT import                                                                                          |
| ----------------- | -------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `domain/`         | stdlib                                                                           | any SDK; `application`, `infrastructure`, `graph`, `adapters`                                            |
| `application/`    | `domain`, stdlib                                                                 | any SDK incl. `langgraph`/`langchain`; `graph`, `infrastructure`, `adapters`                             |
| `infrastructure/` | `domain`, stdlib                                                                 | any SDK incl. `langgraph`/`langchain`; `application`, `graph`, `adapters`                                |
| `graph/` (new)    | `langgraph`, `langchain` (+ `langchain_openai`), `domain`, `application`, stdlib | `adapters`; direct `discord`/`sqlalchemy`/`litellm`; concrete checkpointer/store construction (→ `main`) |
| `adapters/`       | `domain`, I/O SDKs (`discord`, `sqlalchemy`, pgvector, `langchain_openai`), stdlib | `application`, `infrastructure`, `graph`; `langgraph` / `langchain` core |
| `main/`           | all layers                                                                       | —                                                                                                        |

Module moves (#111): `agent_prompt.py`, `kb_chunking.py`, and `specialist_unavailable_reply()`
→ `domain/`; `feedback_digest.py`, `kb_indexing.py`, `subject_provisioning.py` →
`application/`; `agents/a1_coordinator–a6_curator` → `graph/agents/`; `pipeline/` and `publishing/`
orchestration → `turn_graph` nodes; `pipeline/agent_routing.py` and `observability.py`
are **deleted**. Preserved-invariant rules: only the terminal `dispatch` node publishes,
via the `OutboundDispatcher` port; concrete `PostgresSaver`/`PostgresStore` are built in
`main/` and passed to `.compile(...)`, keeping the postgres driver out of `graph/`.

> Superseded (2026-07): `agent_prompt.py` was later removed as dead code; the #111
> move record above is historical.

### 4. Model layer — resolved

Idiomatic LangGraph tool-calling wants a LangChain chat model (`bind_tools`, `ToolNode`).
The university already runs a **deployed LiteLLM proxy**, so the model layer is settled
with **no spike and no proxy stand-up**:

- Use **`init_chat_model("openai:<model>")` / `ChatOpenAI`** pointed at the deployed
  LiteLLM proxy via `base_url` + the LiteLLM key from settings. Model ids come from the
  existing `LITELLM_MODEL_DEFAULT` / `LITELLM_MODEL_REVIEW` env aliases; **no hard-coded
  model names and no direct `litellm` import** in `graph/`.
- **Tool-calling through this path was proven in a prior course exam** — it is not an
  open risk. Provider-swap stays a **proxy-config** concern (the OpenAI-compatible
  interface is stable), so ADR-0000's "model via alias" property is preserved while we
  gain native tool-calling.

This is the single place ADR-0000's LiteLLM choice is relaxed, and it is a settled
trade-off, not a migration risk.

### 5. Invariants preserved — explicitly

- **No agent writes to Discord or Config.** Publishing flows only through the terminal
  `dispatch` node (`OutboundDispatcher`). Every tool is read/classify/propose only, so a
  hallucinated tool call cannot bypass `OutputPolicy` or the teacher confirmation step.
- **Fail closed (#116).** **No node on the turn path raises to express failure.** Each
  safety-critical node calls its pure domain component (which returns a result union
  including an `*Unavailable` variant), writes a plain state flag, and **conditional
  edges — never exceptions** — route to a single `fail_closed` terminal. A global
  `set_node_defaults(error_handler=…)` **backstop** catches any _unforeseen_ crash and
  routes to that same terminal. **No `RetryPolicy`** sits on the safety/policy/dispatch
  nodes (LangGraph retry re-runs a node from the top and would double-publish); the only
  retry is the bounded, per-send retry already inside `RetryingOutboundDispatcher`. Two
  fail-closed kinds: _unforeseen crash_ / _safety-unavailable_ is **hard** (→ `fail_closed`,
  **no STM save** — don't trust the state); policy/dispatch _expected_ unavailability is
  **soft** (the turn completes through `update_session_state`, **STM is saved**, nothing
  substantive publishes). Hard fail-closed publishes a **fixed non-LLM try-again line**
  once via `OutboundDispatcher` (ticket 17) — no model call, no specialist /
  policy-approved body; soft remains silent on the fragment.
- **Subject isolation.** `subject_id` / `user_id` come from `Runtime[Context]`, injected
  by the composition root; they are never checkpointed and never model-supplied. The
  Store namespace is `("ltm", subject_id, user_id)`, the checkpointer `thread_id`
  embeds both,
  and read-tools take only model-chosen args (`query`/`field`). A6's resume-guard
  re-asserts subject-match in-graph as the concrete enforcement.
- **DM-origin privacy.** The `policy` node blocks DM-origin content in public output;
  Store entries carry `origin_visibility`; LangSmith's metadata-only posture (§1) means
  no content egresses at all.
- **Crisis priority (#116).** Crisis-support is a **policy-bypassing dispatch write**
  attempted first and independently; `crisis_escalation` runs in its own node,
  independent of worker outcomes and of the support publish. The substantive tutoring
  answer is suppressed by `OutputPolicy` with `crisis_level` in scope. _(Wording
  correction: crisis forces **suppression of the substantive tutoring answer while still
  publishing crisis-support** — not "forces the terminal".)_
- **A6 stale-check TOCTOU — accepted carry-over (#117).** The per-field
  `observed_source_version` stale-check stays a **best-effort read-then-write** (as
  today; the publish path does not re-check at write time). The small TOCTOU window is an
  **accepted carry-over**, not silently fixed inside a behavior-preserving move. A CAS /
  conditional-publish hardening is recorded as out of scope.

### 6. Migration order (each step behavior-preserving and independently shippable)

Each step is a downstream `/slice`; its acceptance criteria are drawn from the linked
ticket, which holds the full detail.

1. **Dependencies, persistence, and model layer.** Add `langgraph`,
   `langgraph-checkpoint-postgres`, `langchain`, `langchain-openai`, `langsmith`. Build
   `PostgresSaver`/`PostgresStore` in `main/` and pass them to `.compile(...)`
   (`InMemorySaver`/`InMemoryStore` in tests). Wire the model layer per §4
   (`init_chat_model`/`ChatOpenAI` → deployed LiteLLM proxy; ids from
   `LITELLM_MODEL_DEFAULT`/`LITELLM_MODEL_REVIEW`; no direct `litellm` import). Add the
   LangSmith env surface; ship `LANGSMITH_HIDE_INPUTS/OUTPUTS=true` and
   `LANGSMITH_TRACING=false` (local/CI) in `.env.example`.
2. **Repeal rule #2; introduce the six-folder layout (#111).** Repeal ADR-0001 rule #2
   for `langgraph`/`langchain` (this ADR). Carve `graph/` out of `application/`; keep
   `application/` and `infrastructure/` SDK-free (not a bare rename). Enforce the amended
   dependency table with import-boundary checks (inner layers reject `langgraph`/`langchain`;
   `graph/` still rejects `discord`/`sqlalchemy`/`litellm`/`adapters`). Apply the module
   moves; delete `agent_routing.py` and `observability.py`.
3. **`turn_graph` StateGraph (#112).** Model the student turn as the `StateGraph` above
   (student-path only; A4/A6 separate). `TurnState` plain `TypedDict` with the
   durable-vs-per-turn channel split and the `executions` reset-aware reducer; isolation
   keys + ports in `Runtime[Context]`. Delete `route_agent_turn`, `agent_routing.py`, the
   `asyncio.gather` fork; compile with a checkpointer. **Behavior-preserving:**
   safety-unavailable hard-stops before workers and before STM save; the one-time
   direct-shortcut reroute is preserved; workers return candidate replies only.
4. **Native tool-calling + A4 relocation (#113, #120).** Replace the five `json.loads`
   blobs with `bind_tools`/`ToolNode` (order A5/A1 → A3/A6 → A2, the last being A2's only
   real behavior change). Two mechanisms (executed vs forced structured-output); all
   read/classify/propose only; `subject_id`/`user_id` from `Runtime`; abstention explicit
   everywhere; enums from `domain/models.py`. Accepted deltas: A3 multi-field reads
   (single-field regex dropped) with deterministic provenance; A2 model-formulated query
   with **single-shot** retrieval in this migration step (`k=5`; bounded multi-hop +
   reflection land later in [#18](../tickets/18-agent-reasoning-patterns.md)). A4 becomes a
   small scheduler-driven `StateGraph` in `graph/agents/a4_follow_up/`, drafting via `ChatOpenAI`;
   its scheduler remains a driving adapter in `adapters/` behind
   `FollowUpCycleRunner`/`DigestBuilder` ports promoted to `domain/ports/`. A4's
   constants, template fallback, and no-checkpointer stance remain unchanged.
5. **STM → checkpointer, LTM → Store, retention sweep (#114, #122).** STM →
   `PostgresSaver` (`thread_id = user:subject:session_start_ts`); 30-min close stays our
   logic via the pure `SessionResolver` + no-TTL session pointer read by the `main/`
   wrapper; DM binding → Store `("dm_binding", user_id)` with an explicit
   `{subject_id, expires_at}` value refreshed by resolved DM turns;
   LTM → `PostgresStore` ns `("ltm", subject_id, user_id)`, key
   `session_closed_at`, value
   `{topic, session_closed_at, origin_visibility}`. Retire the `MemoryStore` port +
   `InProcessMemoryStore`, `SqlAlchemyLtmStore` + `LtmFactRow` + `LtmStore` port + fake,
   and the open-STM scan; keep close/retention/visibility/isolation **policy** as domain
   logic. Add the hourly `RetentionSweepRunner` (A4 sibling, global, tick order
   sweep→A4→digest) with the shared `close_session` unit (order
   fact→`delete_thread`→pointer, topic-conditional, idempotent, no deletes if the
   fact-write fails).
6. **A6 confirm flow on `interrupt()`/`Command(resume)` (#117, #122).** Confirm loop with
   per-field `status`, `thread_id = a6cfg:{subject_id}:{draft_id}` (`draft_id` minted
   pre-invoke), the 24h staleness guard from the `Runtime` clock (no refresh on partial
   confirm), lifecycle in the `main/` wrapper (`delete_thread` on
   completed/expired/no_fields; re-pause on partial confirm and `ConfigStoreWriteUnavailable`),
   two-layer re-auth on resume (auth/subject mismatch re-pauses non-destructively; only
   expiry deletes), `created_by` audit-only, the best-effort stale-check (TOCTOU accepted),
   and the Store **draft-index** `("a6_draft", subject_id, draft_id)`. Retire the
   `ConfigUpdateDraftStore` port + SQL/fake + its two tables + migration `0004`; keep the
   Config Store, its writer, and `propose_config_fields`.
7. **LangSmith observability (#115).** Env-driven auto-instrumentation; metadata-only
   globally (`HIDE_INPUTS/OUTPUTS=true`); crisis **not** excluded. Delete the whole
   hand-rolled trace stack incl. `NoopTraceRecorder`; "disabled tracing" =
   `LANGSMITH_TRACING=false`. Attach only a minimal scalar safety-metadata set
   (`origin_visibility`/`assistance_mode`/`outcome`/`crisis_level`); never place raw
   content in run metadata/tags/error (discipline, no scrubber). Replace the
   `OBSERVABILITY_*` env trio; the privacy test becomes config-level (assert the
   hide-flags are wired). Cloud LangSmith, personal key, default endpoint.
8. **Safety / policy / dispatch fail-closed nodes — last, reviewed hardest (#116).**
   Implement the §5 routing rule: no node raises; result-type discipline + conditional
   edges to a single `fail_closed` terminal; global `error_handler` backstop; no
   `RetryPolicy` on these nodes; crisis matches today; two fail-closed kinds (hard = no
   STM save + fixed try-again line, soft = STM saved / no fragment). Tests: Layer-1 pure
   `classify`/`evaluate` decisions + Layer-2 `InMemorySaver` with injected **raising**
   fakes proving `fail_closed` is reached with **exactly one** fixed-line dispatch and the
   correct STM-save behavior, plus the crisis matrix.

### 7. Testing strategy — standing note (every step's acceptance criteria honor this)

- The **safety-critical core** — `SafetyClassifier`, `OutputPolicy`, fail-closed dispatch
  routing, subject isolation, DM-origin privacy — stays **pure/deterministic** unit-tested
  with **no LangGraph machinery**. Graph nodes do the I/O and hand raw output to those
  pure rules.
- Other nodes and the `main/` wrappers test with **`InMemorySaver` (+ `InMemoryStore`)
  and a fake chat model** — still no live services.
- Real Postgres and real LangSmith stay behind the **`integration`** marker; tests run
  with `LANGSMITH_TRACING=false`, so zero content egresses by construction.

## Considered alternatives

- **Keep hexagonal, add LangGraph behind an orchestration port** (SDK hidden from
  `application`). Rejected: hides the very graph the course grades, keeps both stacks
  alive, and _increases_ complexity — the opposite of the stated goal.
- **Adopt LangGraph but keep the hand-rolled persistence/observability.** Rejected:
  pays the dependency cost without the simplification payoff.
- **Keep hand-rolled JSON parsing everywhere.** Rejected: five duplicated
  silent-failure defaults, and it cannot express multi-field admin answers or typed
  extraction.
- **`ChatLiteLLM` instead of the OpenAI-compatible proxy path.** Rejected: the deployed
  LiteLLM proxy already exposes an OpenAI-compatible endpoint and tool-calling is proven
  through it (§4), so `ChatOpenAI`/`init_chat_model` is the simpler, verified route.
- **A tool-per-agent for Discord writes / config writes.** Rejected outright: would
  let a model bypass `OutboundDispatcher`, `OutputPolicy`, and the teacher
  confirmation step — a direct invariant violation.
- **Go full LangChain** (all agents as `create_react_agent`, LCEL chains). Rejected
  for now: larger rewrite, and our agents carry bespoke guardrails that map more
  clearly to explicit nodes than to a generic ReAct agent. Revisit per agent.

## Consequences

**Positive**

- One orchestration/persistence/observability stack instead of two; a large net
  deletion of custom infrastructure — the `MemoryStore`/`LtmStore` stack, the
  `TraceRecorder` stack (incl. `NoopTraceRecorder`), the `ConfigUpdateDraftStore` stack
  and its tables, and the `agent_routing.py`/`asyncio.gather`/`observability.py`
  machinery all retire.
- The graded artifacts — a real LangGraph graph and LangSmith traces — fall out of
  the architecture instead of being bolted on.
- One uniform, schema-validated tool path replaces five hand-parsed ones; A3 answers
  mixed admin questions, A6's heaviest parser shrinks to a typed schema, A2 gains a
  model-formulated query and (via [#18](../tickets/18-agent-reasoning-patterns.md))
  bounded multi-hop retrieval with light reflection.
- Durable `interrupt`/`resume` replaces the fragile 24h draft store.

**Negative / trade-offs**

- `graph/` now depends on `langgraph`/`langchain` (ADR-0001 rule #2 repealed for these
  libraries); `application/` and `infrastructure/` stay SDK-free.
- Testability shifts from pure fakes toward `InMemorySaver` + node-level tests at the
  graph edge; the safety-critical core stays pure per §7.
- Provider-agnosticism narrows to what the LiteLLM proxy exposes (§4) — an accepted,
  settled trade-off, not an open risk.
- A heavy dependency now sits on the safety-critical turn path. Mitigated by keeping
  safety / policy / dispatch as explicit, hard-reviewed nodes and by the fail-closed
  routing rule in §5 (no node raises; no `RetryPolicy`; global backstop).
- New durable-persistence consequences the retention sweep must own: orphaned
  checkpoints / stale pointers for students who never return, and never-resumed A6
  drafts (§1 sweep, step 5/6).

## Out of scope

Recorded here so the destination stays fixed; each may return as its own future effort.

- **Streaming** (`stream_mode="messages"`) — a new capability, not behavior-preserving.
- **A2 unbounded / adaptive multi-hop retrieval** — rejected; [#18](../tickets/18-agent-reasoning-patterns.md)
  adopts only **bounded** ReAct (≤3 `search_kb` rounds + one reflection). Open-ended
  planners and unbounded tool loops remain out of scope.
- **`RecursiveCharacterTextSplitter` + overlap for KB chunking** — a retrieval-quality
  upgrade orthogonal to the LangGraph move (ADR-0003 indexing path), needing a reindex +
  retrieval eval; it would also push chunking out of the SDK-free core.
- **Graceful fail-closed fallback message** — **adopted** as ticket 17: hard `fail_closed`
  publishes a fixed non-LLM try-again line once via `OutboundDispatcher`; soft fail-closed
  and crisis copy remain unchanged.
- **CAS / conditional-publish hardening for A6 config writes** — closing the accepted
  stale-check TOCTOU window; a data-integrity hardening beyond the destination and
  negligible for low-concurrency teacher writes (#117).
- **Row-data migration** — **moot: no production data.** All DBs are local and
  disposable, so cutover recreates schema fresh (drop the retired MemoryStore/LTM +
  Config-Update-Draft tables; the new `PostgresSaver`/`PostgresStore` start empty; A6
  drafts drain; LTM facts are not back-filled).
- **Re-litigating "adopt LangGraph"** — settled by this ADR.
- **Executing the refactor** — this ADR is the spec; implementation is the downstream
  `/slice` per §6 step.

## Handoff — spec → implementation

This ADR being Accepted is the destination of wayfinder map #110; the map creates **no
implementation tickets**. To build it: run `/to-tickets` over §6 to create the eight
behavior-preserving migration slices, then build each with `/hexagonal-implementation`
(graph flavor), step 8 reviewed hardest. Feature issues
[#104](https://github.com/lgonzalezrouco/discord_bot/issues/104) /
[#105](https://github.com/lgonzalezrouco/discord_bot/issues/105) /
[#106](https://github.com/lgonzalezrouco/discord_bot/issues/106) are sequenced after the
migration and build on the new `graph/` layer.

## References

- [`0000-team-sync.md`](0000-team-sync.md) — LiteLLM + provider aliases (amended §4)
- [`0001-hexagonal-layout.md`](0001-hexagonal-layout.md) — dependency rule #2 (repealed for `langgraph`/`langchain`)
- [`0002-async-first-ports.md`](0002-async-first-ports.md) — async holds; LangGraph is async-native
- [`0003-vectorstore-pgvector.md`](0003-vectorstore-pgvector.md) — KB retrieval unaffected
- [`docs/agents.md`](../agents.md), [`docs/critical-flows.md`](../critical-flows.md), [`docs/README.md`](../README.md)
- Wayfinder map [#110](https://github.com/lgonzalezrouco/discord_bot/issues/110) and child tickets #111–#117, #120, #122 — the folded decisions
- LangGraph docs: persistence (checkpointer + store), interrupts, `Send` fan-out, tool calling, LangSmith tracing
