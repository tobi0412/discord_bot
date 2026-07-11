---
name: hexagonal-implementation
description: Hexagonal vertical-slice implementation under ADR-0001. Use when building a feature, store, agent flow, pipeline step, or adapter — port first, behavior tests with fakes, domain/application without SDK imports, adapters/infrastructure at the edge.
---

# Hexagonal Implementation

Ship one **vertical slice** — a testable flow across layers, not a horizontal layer dump. Every artifact must respect hexagonal boundaries and [SOLID in ADR-0001](docs/adr/0001-hexagonal-layout.md#solid--hexagonal-conventions-for-this-repo).

Read [`AGENTS.md`](AGENTS.md) required-read order when the slice touches product behavior. Use [`CONTEXT.md`](CONTEXT.md) for implementation vocabulary; product invariants live in [`docs/`](docs/) — **link, do not copy**.

For test philosophy and tracer-bullet pacing, run `/tdd` alongside this skill.

> **⚠️ ADR-0004 in progress — LangGraph adoption.** The repo is migrating orchestration, persistence, observability, and tool-calling onto LangGraph ([ADR-0004](docs/adr/0004-langgraph-and-tool-calling.md); planned on the [wayfinding map #110](https://github.com/lgonzalezrouco/discord_bot/issues/110)). For **orchestration / graph-layer** work the rules below change:
>
> - `application/` becomes **`graph/`**, which **may** import `langgraph`/`langchain` (ADR-0001 rule #2 is repealed for those libraries). The "no SDK imports in `application/`" rule does **not** apply to `graph/`.
> - **Do not hide LangGraph behind a port** (an orchestration or LLM port). ADR-0004 rejects that explicitly — the graph *is* the deliverable, not something to abstract away.
> - `LLMClient`, `MemoryStore`, `TraceRecorder`, and the Config-Update-Draft port are being **retired** in favor of LangGraph primitives (`init_chat_model`/`bind_tools`, checkpointer + store, LangSmith, `interrupt`/`resume`). Don't extend them for new orchestration work.
>
> **What still holds, unchanged:** the **thin domain core** stays hexagonal — `SafetyClassifier`, `OutputPolicy`, subject/privacy isolation, and the crisis protocol remain pure, port-backed, and SDK-free — and **every invariant in §8 is preserved** (ADR-0004 §5). Follow this skill as written for the domain core and for any slice on pre-migration code; for `graph/`-layer work, defer to ADR-0004. (The full rewrite of this skill lands with map ticket #111.)

## 1. Name the slice

Pick one deliverable that crosses layers and can be demonstrated with tests — e.g. one store port + persistence adapter, one pipeline step, one agent flow with fakes.

**Completion:** slice stated in one sentence (flow + ports touched). User confirmed when scope is ambiguous.

## 2. Port first

Define the port in `domain/ports/` before any implementation. Add or extend types in `domain/models.py` when the contract needs shared vocabulary.

- One port per external system or deterministic concern — **interface segregation**, not a god repository.
- Signatures use domain types only — no `discord`, `sqlalchemy`, `litellm`, or SDK types leaking inward.
- Place the future implementation using ADR-0001's component → folder map (I/O → `adapters/`, deterministic rules → `infrastructure/`).

**Completion:** port exists and is importable from `domain`; folder target for the implementation is identified; no adapter or infrastructure code yet.

## 3. Behavior tests with fakes

Write tests that exercise the slice through its **public surface** — application entry point, pipeline step, or port contract — using in-memory fakes that implement the ports.

- Fakes live in test code (or `tests/` helpers), not in production `application/`.
- Assert observable behavior, not call order or private methods.
- Tests must fail because behavior is missing, not because imports are wrong.

**Completion:** at least one behavior test exists and fails for the right reason; no Discord token, database, or live LLM required to run `uv run pytest -m "not integration"`.

## 4. Domain and application

Implement the slice inward:

| Layer | May import | Must not import |
| ----- | ---------- | --------------- |
| `domain/` | stdlib | `application`, `adapters`, `infrastructure` |
| `application/` | `domain`, stdlib | `adapters`, `infrastructure`, SDKs |

Agents (A1–A6) are concrete classes in `application/agents/` — not ports. Add `Protocol`s in `application/` only when tests need swappable collaborators beyond domain ports.

**Completion:** behavior tests pass; `application/` and `domain/` contain zero SDK imports.

## 5. Adapters and infrastructure at the edge

Implement port(s) in the correct outer folder:

- `adapters/discord/`, `adapters/persistence/`, `adapters/llm/` — I/O ports
- `infrastructure/` — deterministic ports (`SafetyClassifier`, `OutputPolicy`, `SubjectRouter`, …)

Outer layers import `domain` only. `OutboundDispatcher` in `adapters/discord/` remains the **only** Discord writer. LiteLLM model IDs come from env aliases — never hard-coded in agent logic.

**Completion:** port implementation(s) satisfy the contract; Liskov semantics honored (e.g. fail-closed on safety paths); still no `application` → `adapters`/`infrastructure` imports.

## 6. Wire in the composition root

Register new implementations in `discord_bot.main` (or the root `main.py` shim). Keep `main` thin — wiring only, no business logic.

**Completion:** slice is reachable end-to-end through composition; logic did not migrate into `main`.

## 7. Boundary audit

Run every check in [BOUNDARIES.md](BOUNDARIES.md).

**Completion:** every rule in BOUNDARIES.md accounted for; violations fixed or explicitly deferred with user agreement.

## 8. Invariant checklist

When the slice touches **safety, privacy, routing, memory, Discord output, feedback, or crisis paths**, state in the PR (or session summary) which invariants you considered. Definitions: [`docs/README.md#non-negotiable-invariants`](docs/README.md#non-negotiable-invariants).

- [ ] `subject_id` isolation preserved
- [ ] `user_id + subject_id` memory isolation preserved
- [ ] No DM-origin content leaked to public channels
- [ ] No direct Discord writes outside `OutboundDispatcher`
- [ ] `OutputPolicy` / `SafetyClassifier` fail-closed behavior respected
- [ ] No complete evaluable solutions or official grading behavior introduced
- [ ] Crisis paths kept separate from tutoring, feedback, and analytics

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
