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

## Mandatory build path

For every slice that will be implemented, follow this order — **do not skip to `/hexagonal-implementation`** until the prior steps are done (maintainer override requires a stated reason; re-run step 2 after override):

```text
/grill-with-docs  →  plan (agreed in chat)  →  /hexagonal-implementation
```

`ready-for-agent` means the issue brief is the contract — it does **not** bypass shaping or planning.

## 1. Locate the slice

If the user passed an issue number, fetch it (`gh issue view <n> --comments`) and read labels, body, and comments.

If no issue number, ask: file a new issue, name an existing one, or continue ad-hoc with a one-sentence slice scope.

**Completion:** issue number recorded, or ad-hoc slice scope stated in one sentence.

## 2. Assign phase

Inspect artifacts — do not guess from the user's mood.

| Phase | Signals |
| ----- | ------- |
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
| triage | `/triage` on this issue | One category + one state label; agent brief posted if `ready-for-agent` ([`AGENT-BRIEF.md`](../triage/AGENT-BRIEF.md)) |
| shape | `/grill-with-docs` | Open questions resolved; terms aligned with `CONTEXT.md` / `docs/`; brief updated if needed; glossary gaps captured |
| plan | **Implementation plan in chat** (use Plan mode when the slice is large or ambiguous) | User confirms a short plan: slice sentence, domain types/ports, layers touched, test strategy, success criteria, key files — before any production code |
| implement | `/hexagonal-implementation` (fresh session; attach issue brief **and** confirmed plan) | Ship gate passes — step 8 of that skill |
| ship | Continue `/hexagonal-implementation` or run gate commands inline | `ruff`, `mypy`, `pytest -m "not integration"` all pass |
| review | Step 9 of `/hexagonal-implementation` — review, then simplifier | User declines, or both passes complete, or inline equivalent acknowledged |
| done | Open PR; link issue | PR description names issue and invariants touched |

### Plan output (minimum)

Before routing to implement, the plan in chat should cover:

1. **Slice sentence** — one testable flow across layers (same bar as hexagonal-implementation step 1).
2. **Ports and types** — what goes in `domain/ports/` and `domain/models.py`.
3. **Layers** — which of `application/`, `adapters/`, `infrastructure/`, `main` are in scope.
4. **Tests** — behavior tests, fakes, fixtures; integration excluded unless requested.
5. **Success criteria** — observable checks that prove the slice is done (tie to issue acceptance criteria, ship gate, and any invariants touched).
6. **Out of scope** — explicit deferrals so the slice stays vertical.

**Completion:** user explicitly confirms the plan (or revises it); agent does not start coding until then.

**Large work** (multi-slice epic): `/to-prd` then `/to-issues` before triaging individual slices — see [workflow.md](../../../docs/agents/workflow.md#large-work).

**Session boundary** (switching human or chat): `/handoff` before closing.

**Completion:** user sees the next `/command`, what done looks like for the current phase, and which issue or brief to attach.

## 4. Confirm

Ask whether to proceed with the recommended skill or jump phase (maintainer override). If they jump, re-run step 2 after they explain why.

**Completion:** user confirms next action or gives an explicit override with reason.
