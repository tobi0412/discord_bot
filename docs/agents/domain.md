# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`CONTEXT.md`** at the repo root — implementation vocabulary for naming in code, tests, and issues.
- **`docs/adr/`** — read ADRs that touch the area you're about to work in.

`CONTEXT-MAP.md` does not exist in this repo (single-context layout). If you work in a multi-context repo elsewhere, read that map instead of assuming a root `CONTEXT.md`.

When a glossary term or ADR is missing, note the gap for `/domain-modeling` rather than inventing synonyms. The `/domain-modeling` skill (reached via `/grill-with-docs` and `/improve-codebase-architecture`) updates `CONTEXT.md` and adds ADRs when terms or decisions crystallize.

## File structure

This repo uses **single-context** layout:

```
/
├── CONTEXT.md
├── docs/adr/
│   ├── 0000-team-sync.md
│   └── 0001-hexagonal-layout.md
└── src/discord_bot/
```

Product behavior, invariants, and agent contracts live in `docs/` (`README.md`, `architecture.md`, `agents.md`, `critical-flows.md`). `CONTEXT.md` holds implementation vocabulary — not a copy of those files.

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in `CONTEXT.md`. Don't drift to synonyms the glossary explicitly avoids.

If the concept you need isn't in the glossary yet, that's a signal — either you're inventing language the project doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag ADR conflicts

If your output contradicts an existing ADR, surface it explicitly rather than silently overriding:

> _Contradicts ADR-0001 (hexagonal layout) — but worth reopening because…_
