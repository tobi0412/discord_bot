# Gap Ticket 1 — Crisis, A4, A5 correctness (implementation backlog)

**Sources**

- Code vs product docs: [`docs/README.md`](../docs/README.md),
  [`docs/agents.md`](../docs/agents.md), [`docs/critical-flows.md`](../docs/critical-flows.md),
  [`docs/architecture.md`](../docs/architecture.md).
- CONSIGNA revalidation (2026-07-21): product capabilities 1–7 are covered; remaining work is
  **implementation correctness** against our own design, not missing CONSIGNA features.
  Academic design deliverables were already handed in; this ticket is for shipping the bot.

**Deployment facts (priority is ship risk, not “bug exists”)**

- Students use the bot across **more than one subject/server** (same Discord DM).
- **A4 follow-up is enabled** where it matters.
- Crisis parent `#BOT-CRISIS-DOCENTE` is **private** (Docente / Ayudante / owner / bot).
  Mention abuse is staff-scoped — fix, but not sole release-blocker.
- Teacher-side outage policy (1.9): **always** send fixed student support copy; **never**
  mark escalation success if case/thread failed; durable retry/alarm; never claim
  “ya avisamos a la cátedra” when that path failed.

**Related deferred UX (not in this file):** [`ux-dm-share-button.md`](ux-dm-share-button.md)
(`publicar:` works; share button later).

---

## Suggested order

**Must:** `1.1 → 1.3 → 1.9 → 2.1 → 1.6`  
**Should:** `2.2 → 1.4 → 3.1`  
**Later:** `1.2, 1.5, 1.7, 1.8, 1.10, 2.3, 3.2, 3.3, 4.1, 5.1–5.3, 6.1`

| Tier       | Meaning                                                                                                                | Items                       |
| ---------- | ---------------------------------------------------------------------------------------------------------------------- | --------------------------- |
| **Must**   | Do not defer: crisis latency, cross-subject DM leak, silent teacher miss, A4 bypassing policy, cheap mention hardening | **1.1, 1.3, 1.9, 2.1, 1.6** |
| **Should** | Fix soon; shipable short-term with eyes open                                                                           | **2.2, 1.4, 3.1**           |
| **Later**  | Real gaps vs docs; deferrable for a careful demo/release                                                               | rest                        |

---

## Conventions (every item)

- Crisis is not tutoring, feedback, or analytics. Cases stay out of digests and LTM.
- Every interaction: exactly one `subject_id`. Student memory: `user_id + subject_id`.
- DM-origin content never appears in public or **cross-subject** teacher surfaces unless the
  student explicitly requests a traced transfer of a specific fragment.
- **Only `OutboundDispatcher` writes** to channels/DMs (unless an item documents a temporary
  exception and a plan to close it).
- `OutputPolicy` must approve publishable student-facing output. Fail closed.
- `domain/` must not import `discord` / SDKs. Ports in `domain/ports/`; adapters at the edge.
- Before done: `uv run lint-imports`, `uv run mypy`, `uv run pytest`.
- Prefer one vertical slice + failing tests first per numbered item.
- Prefer **one PR per numbered item** (or a tight pair like 1.6 + shared mention helpers).
  Label GitHub issues `ready-for-agent` only when a single item is copied out with acceptance
  criteria intact.

---

## Out of scope (closed by product / CONSIGNA decisions)

Do **not** reopen these as gaps in this ticket:

| Topic                          | Decision                                                      |
| ------------------------------ | ------------------------------------------------------------- |
| Quizzes / checklists           | Generated inside A2 replies; prompt-level is enough           |
| Out-of-domain boundary copy    | Current A1 “reformular / consultá a tu docente” is acceptable |
| Nudge to DM for code in public | Not required; public channel = public content                 |
| Multi-materia in one guild     | Intentional: **1 Discord guild = 1 subject**                  |
| Crisis / bienestar as core     | Intentional extension beyond CONSIGNA; keep and harden        |
| Academic design package        | Already delivered (scenarios, matrix, self-eval, etc.)        |
| UX share button                | Deferred → [`ux-dm-share-button.md`](ux-dm-share-button.md)   |

### Already in good shape (do not rework here)

A1 routing / mixed intent, A3 admin, student-turn fail-closed publish path, DM subject binding +
`publicar:` transfer, A2 bounded ReAct + citations + assistance modes (except Later 4.1),
A6 material ingest + button confirm (except Later 5.2), weekly/on-demand digests (embed + text
fallback), hostile digest exclusion + immediate notice _happy path_ (edges: 3.1 / 3.2),
crisis-thread action buttons with close-confirm (text commands remain fallback).

---

# Must

## 1.1 — Escalate on the safety branch, independent of specialists · CRITICAL · L

**Surface:** [`turn_graph.py`](../src/discord_bot/graph/pipeline/turn_graph.py).

**Why Must.** Student support + teacher thread run after `worker_join`. A slow/failing
specialist delays or blocks crisis help — welfare + ops impact.

**Problem.** `crisis_escalation` runs after specialists → `worker_join` → `crisis_escalation`.
Couples crisis to specialist health. Contradicts
[critical-flows.md](../docs/critical-flows.md) (parallel `safety_monitor` vs `agent_routing`).
README diagram may show the wrong join order — fix docs in Later 6.1 after this lands.

**Change.**

- Branch from `safety_node` (or equivalent) into crisis escalation + student support **without
  waiting for specialists**.
- Keep `OutputPolicy` blocking substantive specialist publishes when crisis levels require it.
- Worker failures must not suppress a detected crisis.
- Already-published specialist fragments are not rolled back.

**Acceptance criteria.**

- Forced slow/raising specialist + explicit self-harm → teacher crisis thread + student support
  still complete.
- Test: safety crisis path runs when a worker raises or hangs.
- Graph topology matches safety-first design (README can follow in 6.1).

---

## 1.3 — Subject-scoped DM history expansion · HIGH · L

**Surface:** [`crisis_thread_gateway.py`](../src/discord_bot/adapters/discord/crisis_thread_gateway.py)
`fetch_dm_history`.

**Why Must.** Multi-subject students are expected. Expand today dumps the whole bot↔student DM
→ staff of subject A can see subject B content. Hard privacy break when used.

**Problem.** Implementation drops `subject_id` and fetches the entire DM channel. Violates
subject isolation and “same-subject DM history” in critical-flows / CONTEXT.

**Change.**

- Do **not** expose raw full-channel history until there is a subject-scoped message-ID ledger
  or transcript index written at student-turn time.
- Until then: restrict `@bot ampliar-historial-dm` / button to the **case/session transcript**
  already in the crisis package, or fail closed with a clear staff message.
- Multi-subject privacy tests that fail if cross-subject DM lines appear.

**Interim.** Later 1.2 (richer session buffer) helps but is **not** required for a safe Must:
fail closed or case-transcript-only is enough.

**Acceptance criteria.**

- Expansion for subject A never includes messages attributed to subject B.
- Without a ledger, expansion does not dump the whole DM channel.
- Audit row still recorded for crisis-purpose access.

---

## 1.9 — Truthful outcomes when teacher escalation is unavailable · HIGH · M

**Surface:** turn graph + slash ingress crisis paths.

**Why Must.** Student may get crisis copy while no teacher case/thread exists and telemetry
still looks “ok” → silent staff miss.

**Product decision (locked).**

1. **Always** send the fixed student support body (non-LLM) when crisis level requires support.
2. If create/update of teacher case/thread fails → **do not** mark escalation as success;
   persist durable retryable record / alarm.
3. Student copy must **not** claim the cátedra was notified when that path failed
   (orientation to human/institutional resources is fine).
4. Substantive specialist publishes stay blocked when crisis levels require it.

**Problem.** `GatewayFailed` / `GatewayUnavailable` are often metadata-only while the turn still
sends support and may look completed without a teacher thread. Conflicts with fail-closed
intent unless the student-support exception is explicit and telemetry is honest.

**Change.**

- Explicit terminal / observability outcome for teacher-side failure + durable retry/alarm.
- Document student-support-during-outage in architecture / critical-flows (also 6.1).
- “Fail closed” = no false success; no substantive tutoring; support copy may still send.

**Acceptance criteria.**

- Escalation outage → no success `crisis_escalation_result`; retryable record exists.
- Student still gets fixed support; copy does not falsely claim staff was notified.
- Tests for `GatewayUnavailable` / `GatewayFailed`.

---

## 2.1 — Route A4 drafts through OutputPolicy · HIGH · M

**Surface:** [`a4_follow_up/nodes.py`](../src/discord_bot/graph/agents/a4_follow_up/nodes.py).

**Why Must.** A4 is enabled. Model-produced proactive DMs bypass `OutputPolicy` — breaks the
publishable-output invariant on a live path.

**Problem.** Follow-up text dispatches straight to student DM.

**Change.** Run A4 body through the same guarded publish / policy path as specialist fragments
(DM target, privacy + pedagogical limits). Fail closed if policy unavailable.

**Acceptance criteria.**

- Policy block → no DM send; fallback or skip recorded.
- Unit test with fake `OutputPolicy` that blocks.

---

## 1.6 — Safe mention defaults on untrusted crisis / hostile text · HIGH (quick win) · M

**Surface:** crisis thread gateway; outbound dispatcher defaults; hostile feedback notice.

**Why Must (quick win).** Cheap hardening. Crisis parent is private, so `@everyone` is not
guild-wide — but trigger/transcript/hostile text can still ping Docente/Ayudante. Fix with
Must work; do not block release solely on this if 1.1/1.3/1.9/2.1 are done.

**Problem.** `AllowedMentions(users=True, roles=True)` (or missing suppression) leaves broad
pings possible on untrusted bodies.

**Change.**

- Default bot sends to `discord.AllowedMentions.none()`.
- Intentional staff alerts: narrow role allow-list only.
- Escape or strip mention markup in untrusted bodies before send.

**Acceptance criteria.**

- Trigger body with `@everyone` / arbitrary user mention does not notify those targets.
- Staff role ping on new crisis thread still works where product intends it.
- Tests: trigger, transcript, hostile excerpt.

---

# Should

## 2.2 — Mark `dm_contactable=false` on follow-up DM failure · MEDIUM · S

**Surface:** A4 dispatch +
[`FollowUpStore`](../src/discord_bot/adapters/persistence/sqlalchemy_follow_up_store.py)
(store already can write the flag).

**Why Should.** Failed DMs can retry forever as ops noise. Cheap; do soon after 2.1.

**Problem.** Critical-flows: on DM delivery failure, mark `dm_contactable=false`. A4 skips
failed outcomes but does not update the flag.

**Change.** On definitive DM delivery failure from `OutboundDispatcher`, persist
`dm_contactable=false`. Later A4 eligibility fails closed on that flag.

**Acceptance criteria.**

- Simulated delivery failure flips the preference; next schedule skip is contactability.
- No public fallback naming the student.

---

## 1.4 — Atomic one-active-case / one-thread invariant · HIGH · L

**Surface:**
[`sqlalchemy_crisis_case_store.py`](../src/discord_bot/adapters/persistence/sqlalchemy_crisis_case_store.py),
migration [`0005_crisis_cases.py`](../src/discord_bot/adapters/persistence/alembic/versions/0005_crisis_cases.py),
[`crisis_escalation_protocol.py`](../src/discord_bot/infrastructure/crisis_escalation_protocol.py),
[`crisis_thread_gateway.py`](../src/discord_bot/adapters/discord/crisis_thread_gateway.py).

**Why Should.** Concurrent escalate can duplicate active cases / orphan threads. Rare without
load; fix before scale.

**Problem.** Find-then-create without partial unique on active `(user_id, subject_id)`. Thread
may exist before ref persistence; send failure → orphan + retry creates another. Long packages
can exceed Discord 2000 chars (unsplit).

**Change.**

- Alembic: partial unique for **one active** case per `(user_id, subject_id)`.
- Atomic get-or-create (or claim).
- Persist creation/reservation before relying on Discord thread; support split/attachment
  (see Later 1.7 if crisis stays on gateway).
- Recovery for archived/deleted thread refs (recreate once, update stored ref).

**Acceptance criteria.**

- Concurrent escalate same user+subject → exactly one active case and one thread ref.
- Oversize package still publishes without orphaned empty case.
- Migration backward-compatible (dedupe/fixup if needed).

---

## 3.1 — Hostile escalation even when axis segments are empty · HIGH · M

**Surface:** [`a5_feedback/nodes.py`](../src/discord_bot/graph/agents/a5_feedback/nodes.py).

**Why Should.** Happy-path hostile + valid axes already notifies. Empty-axis hostile and
mid-write failure skip notify.

**Problem.** Hostile with zero valid storage axes takes empty-feedback path and never calls
`hostile_escalation.notify`. Sequential multi-axis writes: failure on the second leaves the
first stored, returns “unavailable”, skips notify.

**Change.**

- If `hostile=true` on voluntary feedback, notify moderation **before** or **independent of**
  successful store (validated raw excerpt when no axis segment exists).
- Transactional / idempotent `add_entries()` (or equivalent).
- Do not claim “derivado” unless notify succeeded or is durably queued (pairs with 3.2).

**Acceptance criteria.**

- Hostile + `not_feedback`-only / empty segments → teacher digest moderation notice.
- Partial multi-axis failure has a defined retry story (no silent orphan without notify).
- Tests for empty-axis hostile and mid-write failure.

---

# Later

## 1.2 — Real session transcript in the crisis package · MEDIUM · M

**Surface:** crisis package builder in turn graph + crisis protocol.

**Why Later.** Staff still get trigger + level + support. Incomplete context, not silence.

**Problem.** [`turn_graph.py`](../src/discord_bot/graph/pipeline/turn_graph.py) sets
`session_transcript=state["message"]` — only the trigger line.

**Change.**

- Short-lived, subject-scoped session transcript buffer (or message-ID ledger). Not ordinary LTM.
- Build package from buffer + trigger.
- Or downgrade docs that call a single line a “session transcript” (6.1).

**Acceptance criteria.**

- Multi-turn same-session package includes prior student/bot turns (bounded).
- Buffer partitioned by `user_id + subject_id`; no cross-subject leakage.
- Tests: single-turn, multi-turn, subject isolation.

---

## 1.5 — `distress` support + safety hold without a crisis case · MEDIUM · M

**Surface:** safety branch + crisis case store + student support copy.

**Why Later.** Soft path vs self-harm escalation; not the hard crisis-thread path.

**Problem.** Docs: `distress` → brief support, human orientation, `safety_hold_until`; no crisis
case unless escalated. Code largely continues normal specialist handling; hold mainly stamped
on case **close**.

**Change.**

- Deterministic distress branch: support + human/institution orientation.
- Store/read user+subject-scoped `safety_hold_until` without an open crisis case.
- A4 paused while hold is active (same API as existing A4 gate).

**Acceptance criteria.**

- `distress` inbound → support + hold; no teacher crisis thread unless level escalates.
- A4 eligibility fails while hold is active.
- Tests: distress-only vs self-harm paths.

---

## 1.7 — Crisis writes via sole writer + thread parent validation · MEDIUM · M

**Surface:** [`crisis_thread_gateway.py`](../src/discord_bot/adapters/discord/crisis_thread_gateway.py)
vs [`outbound_dispatcher.py`](../src/discord_bot/adapters/discord/outbound_dispatcher.py).

**Why Later.** Architectural debt. Hardest mention risk covered by 1.6.

**Problem.** Gateway `thread.send` bypasses sole-writer dispatcher. `_thread()` does not verify
the ref is under the subject’s registered crisis parent.

**Change.**

- Validate thread type + parent channel ID == registered `teacher_crisis` on every send.
- Extend `OutboundDispatcher` with restricted crisis-thread capability, **or** document a
  narrow audited exception and still share split/mention/retry helpers.
- Prefer closing the exception toward the dispatcher over time.

**Acceptance criteria.**

- Stale ref outside subject crisis parent → `GatewayFailed`.
- Oversize crisis payloads split/attach consistently with student publishes.
- Architecture/CONTEXT note the chosen sole-writer story.

---

## 1.8 — Crisis status / severity model matching the docs · MEDIUM · L

**Surface:** domain crisis types, [`CrisisCaseStore`](../src/discord_bot/domain/ports/crisis_case_store.py),
SQLAlchemy model (today mostly `active: bool`).

**Why Later.** `active: bool` is enough to pause A4. Richer statuses are polish + docs alignment.

**Problem.** Docs use `open` / `acknowledged` / `escalated_to_psychology` and priority for
`imminent_risk`. Severity may not bump on re-trigger.

**Change.**

- Model status + max/latest severity + priority; append-only restricted escalation events.
- On re-trigger: update same case/thread; bump severity/priority; audit.
- Staff transitions audited; close still stamps hold.

**Acceptance criteria.**

- Severity escalation on an open case updates stored level and teacher thread package.
- A4 paused for open / acknowledged / escalated_to_psychology per docs.
- Migration path from boolean `active`.

---

## 1.10 — Per-subject crisis resources + provisioning preflight · LOW–MEDIUM · S/M

**Surface:** [`SubjectRegistration`](../src/discord_bot/domain/subject.py),
[`crisis.py`](../src/discord_bot/domain/crisis.py),
[`guild_provisioning.py`](../src/discord_bot/adapters/discord/guild_provisioning.py).

**Why Later.** Ops/onboarding quality. Faculty-wide support copy is OK short-term.

**Problem.** Hard-coded `CRISIS_SUPPORT_BODY`; docs allow per-subject well-being overrides.
Provisioning checks Manage Channels/Roles but not thread/attachment perms for crisis.

**Change.**

- Optional validated crisis-resource fields on subject registration (defaults + override).
- Inject into student support + package builder.
- Preflight thread/attach perms; `GuildProvisioningBlocked` when missing.

**Acceptance criteria.**

- Override contact text appears in student support for that subject.
- Provisioning blocked when bot lacks thread perms required by crisis flow.

---

## 2.3 — Quiet hours / course-active semantics · LOW · S

**Surface:** [`a4_follow_up/predicates.py`](../src/discord_bot/graph/agents/a4_follow_up/predicates.py),
[`graph.py`](../src/discord_bot/graph/agents/a4_follow_up/graph.py), subject registration schedule
fields.

**Why Later.** Docs/code alignment. Not a safety gap.

**Change.**

- Align code + docs on UTC quiet hours (preferred) **or** timezone-aware via `course_timezone`
  — pick one.
- Add course-active gate if product still requires it; otherwise remove from docs (6.1).

**Acceptance criteria.**

- Quiet-hour unit tests with fixed UTC times match documented semantics.
- Course-active either enforced with a test or struck from docs.

---

## 3.2 — Require and honor hostile escalation result · MEDIUM · M

**Surface:** A5 graph context,
[`HostileFeedbackEscalation`](../src/discord_bot/domain/ports/hostile_feedback_escalation.py),
application service, `main` wiring.

**Why Later.** Honesty when notify fails. Follows 3.1.

**Change.**

- Require the port in production composition.
- Consume success/failure; persist retryable moderation outbox/audit on failure.
- Truthful student reply when notice is pending/failed.

**Acceptance criteria.**

- Notify failure → no false “derivado a la autoridad” (or explicit pending wording).
- Outbox/retry path covered by unit test with failing dispatcher fake.

---

## 3.3 — Hard-gate voluntary feedback admission · MEDIUM · S

**Surface:** A1 routing prompts + A5 `explicit` flag.

**Why Later.** Policy sharpening, not CONSIGNA gap. Docs say `/feedback` (or accepted survey)
only; code can store if A1 routes NL to A5 and the classifier finds axes (A5 checks `explicit`
mainly for empty/reject paths).

**Change.**

- Store only when admission is explicit (`/feedback` / survey flag on turn context).
- Natural-language feedback without admission → handoff or refuse store.

**Acceptance criteria.**

- Non-`/feedback` message classified as feedback does not write FeedbackStore.
- `/feedback` path still stores multi-axis excerpts as today.
- Test: soft NL path vs slash path.

---

## 4.1 — Canonical KB fallback when vector search is unavailable · MEDIUM · M

**Surface:** [`a2_tutor/tools.py`](../src/discord_bot/graph/agents/a2_tutor/tools.py), KB store vs
pgvector adapter.

**Why Later.** Availability degradation. KB Store remains canonical; vector is the index.

**Change.** When vector/embedding path is unavailable, fall back to deterministic canonical
material (evaluable `source_label` preload and/or bounded non-vector listing). Do not invent
sources; fail closed only when KB Store itself is down.

**Acceptance criteria.**

- Vector stubbed unavailable + KB rows present → A2 can still cite canonical material.
- Citation ⊆ retrieved still holds.

---

## 5.1 — LTM retention sweep · MEDIUM · M

**Surface:** [`retention_sweep.py`](../src/discord_bot/graph/memory/retention_sweep.py),
[`session_memory.py`](../src/discord_bot/graph/memory/session_memory.py).

**Why Later.** Hygiene vs architecture promise. Sweep closes STM / expires A6 drafts but does
not expire LTM facts.

**Change.** Configurable LTM expiry (course end + window) by `user_id + subject_id`. Document
retention knobs in README/ops.

**Acceptance criteria.** Aged LTM facts removed/ignored after the window; tests with frozen
clock.

---

## 5.2 — A6 Cancel persists draft cancellation · LOW · S

**Surface:** [`config_draft_buttons.py`](../src/discord_bot/adapters/discord/config_draft_buttons.py).

**Why Later.** Cancel removes UI; draft may remain confirmable — teacher UX, not student safety.

**Change.** Cancel marks draft cancelled / deletes index entry and drops or expires checkpoint
so confirm is rejected.

**Acceptance criteria.** After Cancel, confirm `custom_id` rejected; draft not publishable;
unit test cancel → confirm rejection.

---

## 5.3 — Student slash commands revalidate subject roles · MEDIUM · S

**Surface:** [`slash_command_ingress.py`](../src/discord_bot/adapters/discord/slash_command_ingress.py)
vs teacher gateway role revalidation.

**Why Later.** Defense in depth. Teacher path already re-checks registry roles.

**Change.** Subject-scoped student commands: revalidate `student_role_id` (or documented
participant role) via `AuthRoleCheck` / membership reader before side effects.

**Acceptance criteria.**

- User without student role cannot run subject-scoped student commands that mutate
  memory/preferences.
- Tests with fake membership reader.

---

## 6.1 — Documentation alignment · LOW · S

**Why Later.** After Must/Should code lands (especially 1.1, 1.3, 1.9). Until then, mark CONTEXT
promises (session transcript, same-subject DM expand) as **target** or link this ticket.

**Change.**

- Update README diagram + CONTEXT to match safety-first escalate and real expand/transcript
  behavior.
- Strike or implement “course still active” (2.3) and crisis status vocabulary (1.8)
  consistently.
- Document 1.9 student-support-during-outage exception explicitly.

**Acceptance criteria.**

- No doc claims a behavior the tests do not cover for crisis transcript, DM expansion,
  escalation ordering, or outage semantics.

---

# Tracking

| Slice                                  | Tier         | Effort | Depends on                         |
| -------------------------------------- | ------------ | ------ | ---------------------------------- |
| 1.1 safety-branch escalate             | Must         | L      | —                                  |
| 1.3 subject-scoped DM expand           | Must         | L      | fail-closed interim OK without 1.2 |
| 1.9 outage semantics                   | Must         | M      | pairs well after/with 1.1          |
| 2.1 A4 through OutputPolicy            | Must         | M      | —                                  |
| 1.6 mention defaults                   | Must (quick) | M      | —                                  |
| 2.2 `dm_contactable` flag              | Should       | S      | after 2.1                          |
| 1.4 atomic case/thread                 | Should       | L      | —                                  |
| 3.1 hostile empty-axis / partial write | Should       | M      | —                                  |
| 1.2 session transcript                 | Later        | M      | helpful for richer 1.3             |
| 1.5 distress + hold                    | Later        | M      | —                                  |
| 1.7 dispatcher / parent check          | Later        | M      | 1.6                                |
| 1.8 status model                       | Later        | L      | 1.4 helpful                        |
| 1.10 resources + preflight             | Later        | S/M    | —                                  |
| 2.3 quiet hours / course-active        | Later        | S      | —                                  |
| 3.2 honor notify result                | Later        | M      | after 3.1                          |
| 3.3 feedback admission gate            | Later        | S      | —                                  |
| 4.1 KB fallback                        | Later        | M      | —                                  |
| 5.1 LTM retention                      | Later        | M      | —                                  |
| 5.2 A6 cancel persist                  | Later        | S      | —                                  |
| 5.3 student slash role revalidate      | Later        | S      | —                                  |
| 6.1 docs                               | Later        | S      | after related Must/Should          |
| UX share button                        | Deferred     | M      | own ticket                         |
