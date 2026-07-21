# Gap Ticket 1 — Crisis, A4, A5 correctness (full audit backlog)

**Impact:** CRITICAL / HIGH · **Source:** 2026-07-21 full-codebase review vs
[`docs/README.md`](../docs/README.md), [`docs/agents.md`](../docs/agents.md),
[`docs/critical-flows.md`](../docs/critical-flows.md), [`docs/architecture.md`](../docs/architecture.md).

Master backlog of **missing, wrong, or incomplete** behavior.

UX polish from the former `ux-1` / `ux-2` / `ux-3` tickets is **done** (timestamps,
crisis-thread buttons, DM subject picker, config preview embed, channel deep-links,
public reply-threading, digest embeds, destructive-command confirm). Remaining deferred
UX: [`ux-dm-share-button`](ux-dm-share-button.md) (discoverable DM→public transfer button;
`publicar:` text path stays). Do **not** reopen completed UX items here unless a
correctness gap appears.

**Suggested implementation order:** §1 crisis → §2 A4 → §3 A5 → §4 A2/KB → §5 retention & A6 → §6 docs.

## Conventions & invariants (apply to every item)

- Crisis is not tutoring, feedback, or analytics. Restricted cases stay out of digests and LTM.
- Every interaction belongs to exactly one `subject_id`; student memory is `user_id + subject_id`.
- DM-origin content never appears in public or cross-subject teacher surfaces unless the student
  explicitly requests a traced transfer of a specific fragment.
- **Only `OutboundDispatcher` writes to channels/DMs** (unless an item explicitly documents a
  temporary exception and a plan to close it).
- `OutputPolicy` must approve publishable student-facing output. Fail closed.
- `domain/` must not import `discord` / SDKs. Ports in `domain/ports/`; adapters at the edge.
- Boundaries: `uv run lint-imports`, `uv run mypy`, `uv run pytest` before done.
- Prefer vertical slices with failing tests first for each numbered item.

### What's already in good shape (out of scope)

A1 routing / mixed intent, A3 admin, student-turn fail-closed publish path, DM subject binding +
explicit `publicar:` transfer (share **button** deferred — see
[`ux-dm-share-button`](ux-dm-share-button.md)), A2 bounded ReAct + citations + assistance modes
(except §4), A6 material ingest + button confirm (except §5.2), weekly/on-demand digests as
embed + text fallback, hostile digest exclusion + immediate notice _happy path_ (reliability
edges in §3), crisis-thread action buttons with close-confirm (text commands remain fallback).

---

# §1 — Crisis correctness · CRITICAL

## 1.1 — Escalate on the safety branch, independent of specialists · L

**Surface:** student turn graph — [`turn_graph.py`](../src/discord_bot/graph/pipeline/turn_graph.py).

**Problem.** `crisis_escalation` runs after `worker_join` (edges from specialists →
`worker_join` → `crisis_escalation`). A slow or failing A1/A2/A3/A5 delays or prevents teacher
escalation and can couple crisis support to specialist health. This contradicts
[critical-flows.md](../docs/critical-flows.md) (parallel `safety_monitor` vs `agent_routing`;
crisis support publishes from the safety branch) and ADR-0004 intent.
[`README.md`](../README.md) currently diagrams the wrong join order — fix docs in §6.1.

**Change.**

- Branch from `safety_node` (or equivalent) into crisis escalation + student support dispatch
  **without waiting for specialists**.
- Keep `OutputPolicy` blocking substantive specialist publishes when crisis levels require it.
- Worker failures must not suppress a detected crisis.
- Already-published specialist fragments are not rolled back (existing rule).

**Acceptance criteria.**

- With a forced slow/raising specialist and an explicit self-harm message, teacher crisis thread
  - student support still complete.
- Unit/integration test: safety crisis path runs when a worker raises or hangs (use a fake clock /
  cancelable worker).
- Graph topology / README diagram match the safety-first design.

---

## 1.2 — Real session transcript in the crisis package · M

**Surface:** crisis package builder in turn graph + crisis protocol.

**Problem.** [`turn_graph.py`](../src/discord_bot/graph/pipeline/turn_graph.py) sets
`session_transcript=state["message"]` — only the trigger line. Docs require the _current
student–bot session transcript_ in the initial package
([critical-flows.md §Crisis](../docs/critical-flows.md), `CONTEXT.md`).

**Change.**

- Add a short-lived, subject-scoped session transcript buffer (or message-ID ledger) for the
  active student–bot session. Not ordinary LTM; not LangSmith metadata dumps of full bodies
  beyond what the product already allows for crisis.
- Build the package from that buffer + trigger message.
- If a true multi-turn buffer is deferred, **downgrade the docs** and stop calling a single
  message a "session transcript" — but prefer implementing the buffer.

**Acceptance criteria.**

- Multi-turn same-session crisis package includes prior student/bot turns from that session
  (bounded length), not only the trigger.
- Buffer is partitioned by `user_id + subject_id` and cleared/ignored across subjects.
- Tests cover: single-turn, multi-turn, subject isolation.

---

## 1.3 — Subject-scoped DM history expansion · L

**Surface:** [`crisis_thread_gateway.py`](../src/discord_bot/adapters/discord/crisis_thread_gateway.py)
`fetch_dm_history`.

**Problem.** Implementation does `del subject_id` and fetches the entire bot↔student DM channel.
One Discord DM spans subjects → Algebra staff can receive Calculus DM content. Violates subject
isolation and the "same-subject DM history" promise in critical-flows / CONTEXT.

**Change.**

- Do **not** expose raw full-channel history until there is a subject-scoped message-ID ledger
  or transcript index written at student-turn time for that subject.
- Until then: restrict `@bot ampliar-historial-dm` / button equivalent to the **case/session
  transcript** already available to the crisis package, or fail closed with a clear staff message.
- Add multi-subject privacy tests that fail if cross-subject DM lines appear.

**Acceptance criteria.**

- Expansion for subject A never includes messages attributed to subject B.
- If ledger is not ready, expansion does not dump the whole DM channel.
- Audit row still recorded for crisis-purpose access.

---

## 1.4 — Atomic one-active-case / one-thread invariant · L

**Surface:** [`sqlalchemy_crisis_case_store.py`](../src/discord_bot/adapters/persistence/sqlalchemy_crisis_case_store.py),
migration [`0005_crisis_cases.py`](../src/discord_bot/adapters/persistence/alembic/versions/0005_crisis_cases.py),
[`crisis_escalation_protocol.py`](../src/discord_bot/infrastructure/crisis_escalation_protocol.py),
[`crisis_thread_gateway.py`](../src/discord_bot/adapters/discord/crisis_thread_gateway.py).

**Problem.** Find-then-create without a partial unique constraint on active
`(user_id, subject_id)` → duplicate active cases under concurrency. Thread may be created before
ref persistence / initial package send; send failure → orphan thread and retry creates another.
Long trigger + headers can exceed Discord 2000-char limit (unsplit package).

**Change.**

- Alembic: partial unique index/constraint for **one active** case per `(user_id, subject_id)`.
- Atomic get-or-create (or claim) in the store.
- Persist creation/reservation state before relying on Discord thread existence; support
  split/attachment delivery for initial and update packages (reuse dispatcher chunking patterns
  if crisis stays on gateway — see 1.7).
- Define recovery for archived/deleted thread refs (recreate once, update stored ref).

**Acceptance criteria.**

- Concurrent escalate for same user+subject yields exactly one active case and one thread ref.
- Oversize package still publishes (split or attachment) without leaving an orphaned "empty" case.
- Migration is backward-compatible with existing rows (dedupe/fixup if needed).

---

## 1.5 — `distress` support + safety hold without a crisis case · M

**Surface:** safety branch + crisis case store + student support copy.

**Problem.** Docs: `distress` → brief support, human orientation, and `safety_hold_until`; no
crisis case unless escalated. Code largely continues normal specialist handling; hold is mainly
stamped on case **close**.

**Change.**

- Deterministic distress branch: student support message + human/institution orientation.
- Store/read a user+subject-scoped `safety_hold_until` **without** requiring an open crisis case
  (extend port/store as needed).
- A4 remains paused while hold is active (existing A4 gate should consume the same API).

**Acceptance criteria.**

- `distress` inbound → support + hold; no teacher crisis thread unless level escalates.
- A4 eligibility fails while hold is active.
- Tests for distress-only vs self*harm*\* paths.

---

## 1.6 — Safe mention defaults on untrusted crisis / hostile text · M

**Surface:** crisis thread gateway sends; outbound dispatcher defaults;
hostile feedback notice path.

**Problem.** User-controlled trigger text, transcripts, DM history, and hostile excerpts can
create Discord mentions. `AllowedMentions(users=True, roles=True)` leaves `@everyone` possible
by SDK default on some paths; expansion/dispatcher often supply no suppression.

**Change.**

- Default bot sends to `discord.AllowedMentions.none()`.
- Intentional staff alerts: narrow role allow-list only (crisis staff ping / digest moderation).
- Escape or strip mention markup in untrusted bodies before send.

**Acceptance criteria.**

- Trigger body containing `@everyone` / arbitrary user mention does not notify those targets.
- Staff role ping on new crisis thread still works where product intends it.
- Tests cover mention suppression for trigger, transcript, and hostile excerpt.

---

## 1.7 — Crisis writes via sole writer + thread parent validation · M

**Surface:** [`crisis_thread_gateway.py`](../src/discord_bot/adapters/discord/crisis_thread_gateway.py)
vs [`outbound_dispatcher.py`](../src/discord_bot/adapters/discord/outbound_dispatcher.py).

**Problem.** Gateway uses `thread.send` directly, bypassing documented sole-writer dispatcher
(retries, delivery observation, splitting, mention defaults). Crisis-thread **action buttons**
are attached on that same gateway send path (`view=` on the initial package) — interaction
handlers stay interaction-local, but the write itself is still outside `OutboundDispatcher`.
`_thread()` accepts any sendable channel for a stored ref without verifying it is a thread under
the subject's registered crisis parent → stale/bad ref could publish elsewhere.

**Change.**

- Validate thread type + parent channel ID == registered `teacher_crisis` surface on every send.
- Either extend `OutboundDispatcher` with a restricted crisis-thread capability, **or** document
  a narrowly scoped audited exception in architecture docs _and_ still share splitting/mention/
  retry helpers.
- Prefer closing the exception toward the dispatcher over time.

**Acceptance criteria.**

- Stale ref pointing outside the subject crisis parent is rejected (GatewayFailed).
- Oversize crisis payloads split or attach consistently with student publishes.
- Architecture/CONTEXT note the chosen sole-writer story.

---

## 1.8 — Crisis status / severity model matching the docs · L

**Surface:** domain crisis types, [`CrisisCaseStore`](../src/discord_bot/domain/ports/crisis_case_store.py),
SQLAlchemy model (today mostly `active: bool`).

**Problem.** Docs use `open` / `acknowledged` / `escalated_to_psychology` and priority for
`imminent_risk`. Existing cases are not updated when severity rises (ambiguous stays stored as
ambiguous after an imminent update). A4 pause rules refer to those statuses.

**Change.**

- Model status + max/latest severity + priority; append-only restricted escalation events.
- On re-trigger: update same case/thread; bump severity/priority; audit.
- Staff transitions (`acknowledged`, `escalated_to_psychology`) audited; close still stamps hold.

**Acceptance criteria.**

- Severity escalation on an open case updates stored level and teacher thread package.
- A4 paused for open / acknowledged / escalated_to_psychology per docs.
- Migration path from boolean `active`.

---

## 1.9 — Fail-closed / truthful outcomes when escalation is unavailable · M

**Surface:** turn graph + slash ingress crisis paths.

**Problem.** `GatewayFailed` / `GatewayUnavailable` from crisis escalation are often recorded as
metadata while the turn still sends crisis copy and may look "completed" even if no teacher
case/thread exists. Conflicts with hard fail-closed for `CrisisEscalationProtocol` outages
([critical-flows.md §Failure](../docs/critical-flows.md)).

**Change.**

- Drive an explicit terminal outcome + durable retry/alarm (outbox) when teacher-side escalate
  fails.
- If product intentionally still sends student support during outage, document that exception
  and **do not** report escalation as completed to ops/telemetry.

**Acceptance criteria.**

- Escalation outage → no "success" crisis_escalation_result; retryable record exists or hard
  fail-closed for substantive agent publishes as documented.
- Tests for GatewayUnavailable / GatewayFailed.

---

## 1.10 — Per-subject crisis resources + provisioning preflight · S/M

**Surface:** [`SubjectRegistration`](../src/discord_bot/domain/subject.py), support body in
[`crisis.py`](../src/discord_bot/domain/crisis.py),
[`guild_provisioning.py`](../src/discord_bot/adapters/discord/guild_provisioning.py).

**Problem.** Faculty-wide hard-coded `CRISIS_SUPPORT_BODY`; docs allow per-subject well-being
overrides at onboarding. Provisioning checks Manage Channels/Roles but not thread/attachment
perms needed for crisis exports → guild registers then fails in an emergency.

**Change.**

- Optional validated crisis-resource fields on subject registration (defaults + override).
- Inject into student support + package builder.
- Preflight `create_public_threads` / `send_messages_in_threads` / attach as needed; return
  `GuildProvisioningBlocked` when missing.

**Acceptance criteria.**

- Override contact text appears in student support for that subject.
- Provisioning blocked when bot lacks thread perms required by crisis flow.

---

# §2 — A4 Follow-up · HIGH

## 2.1 — Route A4 drafts through OutputPolicy · M

**Surface:** [`a4_follow_up/nodes.py`](../src/discord_bot/graph/agents/a4_follow_up/nodes.py).

**Problem.** Model-produced follow-up text dispatches straight to student DM — bypasses
`OutputPolicy`, violating the publishable-output invariant.

**Change.** Run A4 body through the same guarded publish / policy path used for specialist
fragments (DM target, privacy + pedagogical limits). Fail closed if policy unavailable.

**Acceptance criteria.**

- Policy block → no DM send; fallback or skip recorded.
- Unit test with fake OutputPolicy that blocks.

---

## 2.2 — Mark `dm_contactable=false` on follow-up DM failure · S

**Surface:** A4 dispatch + [`FollowUpStore`](../src/discord_bot/adapters/persistence/sqlalchemy_follow_up_store.py)
(store already can write the flag).

**Problem.** Critical-flows: if DM delivery fails, mark `dm_contactable=false` and never
mention the student publicly. A4 skips failed outcomes but does not update the flag.

**Change.** On definitive DM delivery failure from OutboundDispatcher, persist
`dm_contactable=false`. Subsequent A4 eligibility fails closed on that flag.

**Acceptance criteria.**

- Simulated delivery failure flips the preference; next schedule skip is contactability.
- No public fallback message naming the student.

---

## 2.3 — Quiet hours / course-active semantics · S

**Surface:** [`a4_follow_up/predicates.py`](../src/discord_bot/graph/agents/a4_follow_up/predicates.py),
[`graph.py`](../src/discord_bot/graph/agents/a4_follow_up/graph.py), subject registration schedule
fields.

**Problem.** Quiet-hour comparison uses UTC `now` against stored quiet hours. CONTEXT says
schedule fields are UTC — confirm and **document** that A4 uses UTC consistently; if any
path still implies local course timezone, fix or remove the implication.
Also: docs mention "course still active" but there is no active-course field gating A4.

**Change.**

- Align code + docs on UTC quiet hours (preferred) **or** implement timezone-aware comparison
  from `course_timezone` — pick one, do not leave ambiguity.
- Add course-active gate if product still requires it (Config/registry field); otherwise remove
  the requirement from docs (§6).

**Acceptance criteria.**

- Quiet-hour unit tests with fixed UTC times match documented semantics.
- Course-active either enforced with a test or struck from docs.

---

# §3 — A5 Feedback reliability · HIGH

## 3.1 — Hostile escalation even when axis segments are empty · M

**Surface:** [`a5_feedback/nodes.py`](../src/discord_bot/graph/agents/a5_feedback/nodes.py).

**Problem.** Hostile classification with zero valid storage axes takes the empty-feedback path
and **never** calls `hostile_escalation.notify`. Multi-axis writes are sequential: failure on
the second write leaves the first stored, returns "unavailable", and skips notify → duplicates
on retry and missed staff notice.

**Change.**

- If `hostile=true` on voluntary feedback, notify moderation **before** or **independent of**
  successful store (use validated raw excerpt when no axis segment exists).
- Add transactional / idempotent `add_entries()` (or equivalent) so multi-axis is all-or-nothing
  or safely retryable.
- Do not claim "derivado" unless notify succeeded or is durably queued.

**Acceptance criteria.**

- Hostile + `not_feedback`-only / empty segments → teacher digest moderation notice.
- Partial multi-axis failure does not leave orphan first entry without a defined retry story.
- Tests for empty-axis hostile and mid-write failure.

---

## 3.2 — Require and honor hostile escalation result · M

**Surface:** A5 graph context, [`HostileFeedbackEscalation`](../src/discord_bot/domain/ports/hostile_feedback_escalation.py),
application service, `main` wiring.

**Problem.** Port is optional; `notify` result is ignored. Student copy can say the message is
referred to authority when delivery failed or the port was absent. Initial specialist build in
`main` may construct A5 without the dependency before replacement.

**Change.**

- Require the port in production composition.
- Consume success/failure; persist retryable moderation outbox/audit on failure.
- Truthful student reply when notice is pending/failed.

**Acceptance criteria.**

- Notify failure → no false "derivado a la autoridad" success copy (or explicit pending wording).
- Outbox/retry path covered by unit test with failing dispatcher fake.

---

## 3.3 — Hard-gate voluntary feedback admission · S

**Surface:** A1 routing prompts + A5 `explicit` flag.

**Problem.** Docs: feedback only via `/feedback` or accepted survey. A1 can route natural-language
"feedback" to A5; A5 may store when classification succeeds even if admission is soft.

**Change.**

- Enforce store only when admission is explicit (`/feedback` / survey flag) or documented
  survey acceptance is set on turn context.
- Natural-language feedback without admission → handoff or refuse store (honest criticism still
  only through voluntary channel).

**Acceptance criteria.**

- Non-`/feedback` message classified as feedback does not write FeedbackStore.
- `/feedback` path still stores multi-axis excerpts as today.
- Test for soft NL path vs slash path.

---

# §4 — A2 / KB degradation · MEDIUM

## 4.1 — Canonical KB fallback when vector search is unavailable · M

**Surface:** [`a2_tutor/tools.py`](../src/discord_bot/graph/agents/a2_tutor/tools.py), KB store vs
pgvector adapter.

**Problem.** Embeddings/vector infra down → retrieval treated as unavailable even though
canonical KB text exists. Architecture: KB Store remains canonical; vector index is separate.

**Change.**

- When vector/embedding path is unavailable, fall back to deterministic canonical material
  selection (e.g. active-evaluable `source_label` preload already exists; extend for general
  theory with bounded non-vector listing or keyword/filter — keep citations honest).
- Do not invent sources; fail closed only when KB Store itself is down.

**Acceptance criteria.**

- With vector store stubbed unavailable and KB rows present, A2 can still cite canonical material
  for at least the evaluable-label and/or bounded fallback path.
- Citation ⊆ retrieved still holds.

---

# §5 — Retention, A6, slash auth · MEDIUM / LOW

## 5.1 — LTM retention sweep · M

**Surface:** [`retention_sweep.py`](../src/discord_bot/graph/memory/retention_sweep.py),
[`session_memory.py`](../src/discord_bot/graph/memory/session_memory.py).

**Problem.** Architecture: LTM lasts for the course plus a retention window. Sweep closes STM /
expires A6 drafts but does not expire LTM learning facts.

**Change.** Implement configurable LTM expiry (course end + window) partitioned by
`user_id + subject_id`. Document retention knobs in README/ops.

**Acceptance criteria.**

- Aged LTM facts are removed/ignored after the window; tests with frozen clock.

---

## 5.2 — A6 Cancel persists draft cancellation · S

**Surface:** [`config_draft_buttons.py`](../src/discord_bot/adapters/discord/config_draft_buttons.py).

**Problem.** Cancel only removes UI; checkpoint/index draft may remain confirmable.

**Change.** Cancel marks draft cancelled / deletes index entry and drops or expires checkpoint
so confirm is rejected.

**Acceptance criteria.**

- After Cancel, confirm custom_id is rejected; draft not publishable.
- Unit test for cancel → confirm rejection.

---

## 5.3 — Student slash commands revalidate subject roles · S

**Surface:** [`slash_command_ingress.py`](../src/discord_bot/adapters/discord/slash_command_ingress.py)
vs teacher gateway role revalidation.

**Problem.** Teacher commands re-check registry role IDs; many student commands rely mainly on
Discord command permissions / markers.

**Change.** Where a command is subject-scoped, revalidate `student_role_id` (or documented
participant role) via `AuthRoleCheck` / membership reader before side effects.

**Acceptance criteria.**

- User without student role in that guild cannot run subject-scoped student commands that mutate
  memory/preferences.
- Tests with fake membership reader.

---

# §6 — Documentation alignment · S

## 6.1 — Resolve README / ADR vs critical-flows on crisis join order

**Problem.** README (and possibly older diagrams) show `worker_join → crisis_escalation` while
critical-flows + ADR require safety-branch independence. CONTEXT promises same-subject DM
history and session transcript that code does not yet provide.

**Change.**

- After §1.1–1.3 land, update README diagram + CONTEXT to match reality.
- Until then, mark CONTEXT promises as "target" or link this ticket so agents do not treat
  unimplemented behavior as done.
- Strike or implement "course still active" (§2.3) and crisis status vocabulary (§1.8) consistently.

**Acceptance criteria.**

- No doc claims a behavior the tests do not cover for crisis transcript, DM expansion, or
  escalation ordering.

---

# Tracking / split guidance

| Slice                         | Effort | Depends on                 |
| ----------------------------- | ------ | -------------------------- |
| 1.1 safety-branch escalate    | L      | —                          |
| 1.2 session transcript        | M      | helpful before 1.3         |
| 1.3 subject-scoped DM expand  | L      | 1.2 or fail-closed interim |
| 1.4 atomic case/thread        | L      | —                          |
| 1.5 distress + hold           | M      | —                          |
| 1.6 mention defaults          | M      | pairs with 1.7             |
| 1.7 dispatcher / parent check | M      | 1.6                        |
| 1.8 status model              | L      | 1.4                        |
| 1.9 outage semantics          | M      | 1.1                        |
| 1.10 resources + preflight    | S/M    | —                          |
| 2.1–2.3 A4                    | S–M    | —                          |
| 3.1–3.3 A5                    | S–M    | —                          |
| 4.1 KB fallback               | M      | —                          |
| 5.1–5.3                       | S–M    | —                          |
| 6.1 docs                      | S      | after related code         |

Prefer **one PR per numbered item** (or a tight pair like 1.6+1.7). Label GitHub issues
`ready-for-agent` only when a single item is copied out with acceptance criteria intact.
