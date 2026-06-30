---
name: slice
description: Route a vertical slice through triage, shaping, implementation, review, and simplify.
argument-hint: "Issue number (e.g. 42) or the phase you're on"
disable-model-invocation: true
---

# Slice

Router for one **vertical slice** — a testable flow across layers, not a horizontal layer dump.

Human guide: [`docs/agents/workflow.md`](../../../docs/agents/workflow.md). Issue tracker config: [`docs/agents/issue-tracker.md`](../../../docs/agents/issue-tracker.md).

If tracker or label vocabulary is missing, tell the user to run `/setup-matt-pocock-skills` once and stop.

## 1. Locate the slice

If the user passed an issue number, fetch it (`gh issue view <n> --comments`) and read labels, body, and comments.

If no issue number, ask: file a new issue, name an existing one, or continue ad-hoc with a one-sentence slice scope.

**Completion:** issue number recorded, or ad-hoc slice scope stated in one sentence.

## 2. Assign phase

Inspect artifacts — do not guess from the user's mood.

| Phase | Signals |
| ----- | ------- |
| **triage** | No `ready-for-agent` / `ready-for-human` label; no agent brief; or label is `needs-triage` / `needs-info` |
| **shape** | Spec is fuzzy — open questions, missing acceptance criteria, or conflicting terms; brief not durable |
| **implement** | `ready-for-agent` (or `ready-for-human` with user choosing to implement) and agent brief exists |
| **ship** | Code on branch; ship gate not yet green |
| **review** | Ship gate green; no review or simplifier pass yet |
| **done** | Brief satisfied, ship gate green, review and simplifier complete (or explicitly declined) |

**Completion:** exactly one phase named and the signals that justify it stated to the user.

## 3. Route

Name **one** next skill. User-invoked skills fire only when the human types them — recommend the command; do not pretend you invoked it.

| Phase | Next skill | Done when |
| ----- | ---------- | --------- |
| triage | `/triage` on this issue | One category + one state label; agent brief posted if `ready-for-agent` ([`AGENT-BRIEF.md`](../triage/AGENT-BRIEF.md)) |
| shape | `/grill-with-docs` | Open questions resolved; decisions in `CONTEXT.md` / `docs/adr/`; brief updated |
| implement | `/hexagonal-implementation` (fresh session; point at issue brief) | Ship gate passes — step 8 of that skill |
| ship | Continue `/hexagonal-implementation` or run gate commands inline | `ruff`, `mypy`, `pytest -m "not integration"` all pass |
| review | Step 9 of `/hexagonal-implementation` — review, then simplifier | User declines, or both passes complete, or inline equivalent acknowledged |
| done | Open PR; link issue | PR description names issue and invariants touched |

**Large work** (multi-slice epic): `/to-prd` then `/to-issues` before triaging individual slices — see [workflow.md](../../../docs/agents/workflow.md#large-work).

**Session boundary** (switching human or chat): `/handoff` before closing.

**Completion:** user sees the next `/command`, what done looks like for the current phase, and which issue or brief to attach.

## 4. Confirm

Ask whether to proceed with the recommended skill or jump phase (maintainer override). If they jump, re-run step 2 after they explain why.

**Completion:** user confirms next action or gives an explicit override with reason.
