---
name: slice
description: Route a vertical slice through triage, shaping, planning, implementation, review, and simplify.
argument-hint: "Issue number (e.g. 42) or the phase you're on"
disable-model-invocation: true
---

# Slice

Router for one **vertical slice** — a testable flow across layers, not a horizontal layer dump.

Human guide: [`docs/agents/workflow.md`](../../../docs/agents/workflow.md). Issue tracker config: [`docs/agents/issue-tracker.md`](../../../docs/agents/issue-tracker.md).

If tracker or label vocabulary is missing, tell the user to run `/setup-matt-pocock-skills` once and stop.

> **Layer model (ADR-0004).** Six layers: `domain` (pure rules + ports), `application` (SDK-free port-orchestrating use-cases), `infrastructure` (framework-free deterministic rules), **`graph`** (the LangGraph StateGraph — nodes/subgraphs, tools, state, checkpointer/store wiring), `adapters`, `main`. Every slice is one of two **flavors** — a *core* slice (framework-free, port-first, fakes) or a *graph* slice (LangGraph-native, `InMemorySaver` + fake chat model). LangGraph lives only in `graph/` and must **not** be hidden behind a port. Full build rules and the dependency table live in `/hexagonal-implementation`.

## Mandatory build path

For every slice that will be implemented, follow this order — **do not skip to `/hexagonal-implementation`** until the prior steps are done (maintainer override requires a stated reason; re-run step 2 after override):

```text
/grill-with-docs  →  plan (agreed in chat)  →  /hexagonal-implementation
```

`ready-for-agent` means the issue brief is the contract — it does **not** bypass shaping or planning.

## Dependency gate (GitHub Relationships)

An issue is **actionable** when it has **no open blockers** in GitHub **Relationships → Blocked by**. Closed blockers do not block.

```bash
# One issue — open blockers only
gh issue view <n> --json number,title,state,blockedBy,blocking,labels \
  --jq '{number, title, open_blockers: [.blockedBy.nodes[] | select(.state == "OPEN") | {number, title}]}'

# Actionable ready-for-agent issues (no open blockers)
gh issue list --state open --label ready-for-agent --json number,title,blockedBy \
  --jq '[.[] | select([.blockedBy.nodes[]? | select(.state == "OPEN")] | length == 0) | {number, title}]'
```

When listing slice candidates, **only show actionable issues**. When the user names or passes a blocked issue, stop and name the open blockers — do not route to shape, plan, or implement unless the maintainer overrides with a stated reason.

`/slice` works **only on existing tracker issues**. Do not propose filing a new issue, ad-hoc scope, or inventing work in this session.

## When no actionable issues exist

Stop after listing. Tell the user:

1. `/grill-with-docs` — review the codebase against `docs/` and identify what is still missing for the project to be done
2. `/to-tickets` — create a new set of tickets from that gap analysis

Do not route to shape, plan, or implement until at least one actionable issue exists.

## 1. Locate the slice

If the user passed an issue number, fetch it (`gh issue view <n> --comments --json blockedBy`). If the issue does not exist, say so and list actionable issues (if any); stop. If it is **closed**, say so and list actionable issues (if any); stop.

Read labels, body, comments, and **open blockers**.

If no issue number, list actionable `ready-for-agent` issues (command above). If the list is empty, follow **When no actionable issues exist** and stop. Otherwise ask the user to pick one by number.

**Completion:** existing issue number recorded (and confirmed actionable, or override noted).

## 2. Assign phase

Inspect artifacts — do not guess from the user's mood.

| Phase | Signals |
| ----- | ------- |
| **backlog-empty** | Zero actionable `ready-for-agent` issues on the tracker |
| **blocked** | GitHub Relationships: one or more **open** issues in `blockedBy` |
| **triage** | No `ready-for-agent` / `ready-for-human` label; no agent brief; or label is `needs-triage` / `needs-info` |
| **shape** | Spec is fuzzy — open questions, missing acceptance criteria, or conflicting terms; brief not durable; **or** `/grill-with-docs` has not been run for this slice yet |
| **plan** | Grill complete (or spec was already sharp and user explicitly skipped grill); brief exists; **no user-confirmed implementation plan** for this slice |
| **implement** | User confirmed an implementation plan; ready to code; no slice code on branch yet (or user is restarting the slice) |
| **ship** | Code on branch; ship gate not yet green |
| **review** | Ship gate green; no review or simplifier pass yet |
| **done** | Brief satisfied, ship gate green, review and simplifier complete (or explicitly declined) |

**Completion:** exactly one phase named and the signals that justify it stated to the user.

## 3. Route

Name **one** next skill. User-invoked skills fire only when the human types them — recommend the command; do not pretend you invoked it.

| Phase | Next skill | Done when |
| ----- | ---------- | --------- |
| backlog-empty | `/grill-with-docs` then `/to-tickets` | New actionable issues exist on the tracker |
| blocked | `/slice <open-blocker#>` or pick from actionable list | User selects an actionable issue, or maintainer override with reason |
| triage | `/triage` on this issue | One category + one state label; agent brief posted if `ready-for-agent` ([`AGENT-BRIEF.md`](../triage/AGENT-BRIEF.md)) |
| shape | `/grill-with-docs` | Open questions resolved; terms aligned with `CONTEXT.md` / `docs/`; brief updated if needed; glossary gaps captured |
| plan | **Implementation plan in chat** (use Plan mode when the slice is large or ambiguous) | User confirms a short plan: slice sentence, domain types/ports, layers touched, test strategy, success criteria, key files — before any production code |
| implement | `/hexagonal-implementation` (fresh session; attach issue brief **and** confirmed plan) | Ship gate passes — step 8 of that skill |
| ship | Continue `/hexagonal-implementation` or run gate commands inline | `ruff`, `mypy`, `pytest -m "not integration"` all pass |
| review | Step 9 of `/hexagonal-implementation` — review, then simplifier | User declines, or both passes complete, or inline equivalent acknowledged |
| done | Open PR; link issue | PR description names issue and invariants touched |

### Plan output (minimum)

Before routing to implement, the plan in chat should cover:

1. **Slice sentence + flavor** — one testable flow across layers, and whether it is a *core* slice, a *graph* slice, or both (same bar as hexagonal-implementation step 1).
2. **Contract** — for a core slice: ports in `domain/ports/` + types in `domain/models.py`. For a graph slice: the graph-state contribution (`TypedDict` fields + reducers) and any tool schema — **no port wrapping LangGraph**.
3. **Layers** — which of `domain/`, `application/`, `infrastructure/`, `graph/`, `adapters/`, `main` are in scope.
4. **Tests** — core: behavior tests with port fakes; graph: `InMemorySaver` + fake chat model. Real Postgres/LangSmith behind the `integration` marker unless requested.
5. **Success criteria** — observable checks that prove the slice is done (tie to issue acceptance criteria, ship gate, and any invariants touched).
6. **Out of scope** — explicit deferrals so the slice stays vertical.

**Completion:** user explicitly confirms the plan (or revises it); agent does not start coding until then.

**Large work** (multi-slice epic): if the path is unclear or spans many sessions, `/wayfinder` first; once the work is understood, `/to-spec` then `/to-tickets` before triaging individual slices — see [workflow.md](../../../docs/agents/workflow.md#large-work).

**Session boundary** (switching human or chat): `/handoff` before closing.

**Completion:** user sees the next `/command`, what done looks like for the current phase, and which issue or brief to attach.

## 4. Confirm

Ask whether to proceed with the recommended skill or jump phase (maintainer override). If they jump, re-run step 2 after they explain why.

**Completion:** user confirms next action or gives an explicit override with reason.
