# Vertical slice workflow

How the team takes one **vertical slice** from issue to merge using repo skills. Entry point: `/slice` (pass an issue number, e.g. `/slice 42`).

Skills live in `.agents/skills/` (Cursor) and `.claude/skills/` (Claude Code).

## Prerequisites

Run once per clone if `docs/agents/` is missing or stale:

```text
/setup-matt-pocock-skills
```

That wires the issue tracker, triage labels, and domain doc layout. See also [`issue-tracker.md`](issue-tracker.md), [`triage-labels.md`](triage-labels.md), [`domain.md`](domain.md).

Before coding on product behavior, read the order in [`AGENTS.md`](../../AGENTS.md#required-read-order).

## Pipeline

```mermaid
flowchart LR
  A[Issue] --> B["/triage"]
  B --> C{Spec clear?}
  C -->|no| D["/grill-with-docs"]
  C -->|yes| E[Agent brief]
  D --> E
  E --> F["ready-for-agent"]
  F --> G["/hexagonal-implementation"]
  G --> H[Ship gate]
  H --> I[Review + simplify]
  I --> J[PR]
```

| Phase     | Skill                                | Gate                                                                                                      |
| --------- | ------------------------------------ | --------------------------------------------------------------------------------------------------------- |
| Triage    | `/triage`                            | Labels applied; [agent brief](../../.agents/skills/triage/AGENT-BRIEF.md) on issue when `ready-for-agent` |
| Shape     | `/grill-with-docs`                   | Decisions in `CONTEXT.md` / `docs/adr/`; brief has testable acceptance criteria                           |
| Implement | `/hexagonal-implementation` + `/tdd` | Port-first vertical slice; hex boundaries respected                                                       |
| Ship      | Step 8 of hexagonal-implementation   | `ruff`, `mypy`, `pytest -m "not integration"` pass                                                        |
| Review    | Step 9 of hexagonal-implementation   | Review pass, then simplifier (or inline equivalent)                                                       |
| Merge     | PR                                   | CI green; invariants checklist if applicable ([`CONTRIBUTING.md`](../../CONTRIBUTING.md))                 |

## Labels as gates

Triage state labels ([`triage-labels.md`](triage-labels.md)):

| Label             | Meaning                                                     |
| ----------------- | ----------------------------------------------------------- |
| `needs-triage`    | Not evaluated yet — run `/triage`                           |
| `needs-info`      | Waiting on reporter — do not implement                      |
| `ready-for-agent` | Brief is the contract — safe to `/hexagonal-implementation` |
| `ready-for-human` | Needs a person (merge, pairing, judgment call)              |
| `wontfix`         | Closed                                                      |

Do not implement against `needs-triage` or `needs-info`. The **agent brief** (not the original issue body alone) is the specification once an issue is `ready-for-agent`.

## Sessions

- **Shape and triage** can stay in one chat.
- **Implement** in a **fresh session**: `/hexagonal-implementation` with the issue number and brief — less stale context, cleaner boundary audit.
- **Hand off** between people or chats: `/handoff` (includes suggested next skills).

## Large work

Multi-slice epics. Pick by how clear the path is:

- **Path unclear / spans many sessions** — `/wayfinder` first. It charts the work
  as a map of investigation tickets and resolves them one at a time until the route
  is clear, then feeds into the steps below.
- **Well understood** — skip straight to:
  1. `/to-spec` — one spec issue (the document some call a PRD)
  2. `/to-tickets` — break the spec into tracer-bullet tickets
- Then `/slice` per ticket — normal pipeline for each slice.

## Review and simplify

After the ship gate, step 9 of `/hexagonal-implementation` runs **review** then **simplifier** on the slice diff. Scope: changed files only; behavior must not change.

If your environment exposes dedicated review or simplifier tools, use those. Otherwise the agent performs an equivalent inline pass. Either way, do not skip this step before opening a PR unless you explicitly decline and note why in the PR.

## Quick reference

```text
/slice 42              # where are we on issue 42?
/triage 42             # classify, verify, write brief
/grill-with-docs       # sharpen fuzzy spec + write ADRs
/hexagonal-implementation   # implement issue 42 (fresh session)
/handoff               # pass to next person/session
```

Human review expectations: [`CONTRIBUTING.md`](../../CONTRIBUTING.md#review-expectations).
