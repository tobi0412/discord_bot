# Contributing

Guidelines for the 5-person team working on this repo.

## Branch naming

Use short, descriptive prefixes:

| Prefix | Use for |
| ------ | ------- |
| `feat/` | New feature or vertical slice |
| `fix/` | Bug fix |
| `docs/` | Documentation only |
| `refactor/` | Behavior-preserving restructuring |
| `test/` | Test additions or fixes |

Examples: `feat/a3-config-query`, `fix/output-policy-leak`, `docs/update-readme`.

## Pull requests

- **Keep PRs small** — prefer vertical slices that deliver something testable end-to-end (e.g. one store port + adapter + tests) over large layer-only changes.
- **Explain intent** in the PR description: what flow or invariant does this touch?
- **Install pre-commit hooks** once per clone so commits run the same checks as CI:

  ```bash
  uv run pre-commit install
  ```

- **Run local checks** before requesting review (or run all hooks explicitly):

  ```bash
  uv run pre-commit run --all-files
  ```

  Equivalent individual commands:

  ```bash
  uv run ruff check .
  uv run ruff format --check .
  uv run mypy
  uv run pytest -m "not integration"
  ```

- **CI must be green** before merge. The [CI workflow](.github/workflows/ci.yml) runs the same quality gate on every push and pull request.

## Review expectations

Reviewers should verify:

- Changes respect hexagonal boundaries ([`docs/adr/0001-hexagonal-layout.md`](docs/adr/0001-hexagonal-layout.md)).
- No agent or application code imports Discord, SQLAlchemy, or LiteLLM directly.
- Tests cover new behavior where practical (unit tests with fakes; no Discord token required).

## Invariant checklist

When your PR touches **safety, privacy, routing, memory, Discord output, feedback, or crisis paths**, call out in the PR description which invariants you considered. Reference [`docs/README.md`](docs/README.md#non-negotiable-invariants):

- [ ] `subject_id` isolation preserved
- [ ] `user_id + subject_id` memory isolation preserved
- [ ] No DM-origin content leaked to public channels
- [ ] No direct Discord writes outside `OutboundDispatcher`
- [ ] `OutputPolicy` / `SafetyClassifier` fail-closed behavior respected
- [ ] No complete evaluable solutions or official grading behavior introduced
- [ ] Crisis paths kept separate from tutoring, feedback, and analytics

## Branch protection

`main` is protected:

- **Pull requests only** — direct commits to `main` are not allowed; land changes via a PR.
- **Squash and merge only** — merge commits and rebase merges are disabled.
- **CI must pass** — the **CI** status check (_Lint, type-check, unit tests_) must pass before merge.
- Branches should be up to date with `main` when merging.

## Issue tracker

[GitHub Issues](https://github.com/lgonzalezrouco/discord_bot/issues) — file bugs and feature work as vertical-slice issues when possible. See the open milestone for the current set of slices.

Suggested labels: `infrastructure`, `agent`, `adapter`, `safety`, `good-first-issue`.

## AI-assisted development

Human and AI contributors should read [`AGENTS.md`](AGENTS.md) before coding. [`CLAUDE.md`](CLAUDE.md) points Claude Code to the same guide.
