# Gap Ticket 2 — Agent quality (transversal improvements)

**Source:** 2026-07-21 agent implementation review (A1–A6 vs product story).

**Scope:** Cross-cutting upgrades that raise how the multi-agent system *feels* and
*behaves*, beyond the correctness backlog in
[`gap-1-crisis-a4-a5-correctness.md`](gap-1-crisis-a4-a5-correctness.md).

**Not in scope here:** crisis graph ordering, A4→OutputPolicy, DM expand privacy,
hostile notify edges, academic design deliverables. Those stay in gap-1 / UX tickets.

**Product framing:** the architecture is solid (router → specialists → infra publishes).
These items close the gap between “correct on paper” and “convincing as a tutoring
system with memory, honest sources, and real coordination.”

### Suggested order

**High leverage:** `1 → 2 → 3`  
**Demo / defense polish:** `4`  
**Maintainability:** `5`

| # | Improvement | Status | Why it matters |
| - | ----------- | ------ | -------------- |
| 1 | Close the memory loop (A2 reads LTM/STM continuity) | Open | LTM today mostly feeds A4; tutoring still feels amnesiac |
| 2 | Honest citations (no cite-all / weak provenance) | **Done** (2026-07-21) | Undermines the academic trust A2 sells |
| 3 | A1 as a real decomposer (spans / sub-task text) | Open | Parallel specialists currently share the full message |
| 4 | Per-agent observability for defense & ops | **Done** (2026-07-21) | Traces sell the SMA story better than a new tool |
| 5 | Less regex, more structured choice where it hurts | Open | A1/A3 keyword lists rot; paraphrases break silently |

---

## Conventions

- Prefer vertical slices with failing tests first.
- `domain/` stays SDK-free; adapters at the edge.
- Do not invent sources; fail closed when policy / retrieval truth is unavailable.
- Memory remains partitioned by `user_id + subject_id`; never inject DM-origin detail
  into public replies.
- Before done: `uv run lint-imports`, `uv run mypy`, `uv run pytest`.
- Prefer one PR per numbered item.

---

# 1 — Close the memory loop · HIGH · M

## Problem

A2 already **proposes** a short learning topic (`proposed_memory_topic`) that lands in
STM and becomes an LTM close-fact when the session ends. A4 later reads those facts as
follow-up opportunities.

What does **not** happen: when the student comes back (new session or continuing sticky
turn), A2’s `handle()` only receives `subject_id`, `message`, `assistance_mode`, and
optional `validated_code`. Docs promise an **allowed memory summary** input
([`docs/agents.md`](../docs/agents.md) A2), but the tutor prompt never sees continuity.

Net effect: the product story is “memory + proactive follow-up”, but the tutoring agent
itself behaves as if every session starts from zero. A4 remembering “grafos” while A2
asks the student to re-explain the same stuck point feels inconsistent.

## Why this is transversal

Touches MemoryStore / SessionMemory (read path), turn graph / specialist invocation
(wiring), A2 prompts/state (consumption), and privacy labeling (`origin_visibility` must
still constrain what can be echoed publicly).

## Change

1. Define a small, allowlisted **continuity summary** shape (e.g. last topic, optional
   coarse state if you later store it — start with topic only). Never include raw code,
   full transcripts, or DM bodies.
2. At turn start, resolve continuity the same way STM seeding already does
   (`SessionMemory.latest_continuity` / open STM `active_intent`), respecting
   `origin_visibility`.
3. Pass that summary into A2 (new optional arg on `handle` / context field).
4. Prompt: one short block — “Continuidad (si aplica): la última vez trabajaron {topic}.
   Úsala solo para enganchar; no inventes progreso ni asumas que el estudiante lo
   recuerda.”
5. Guardrails:
   - If origin was `dm` and the current turn is `public`, either omit the summary or
     reduce to a non-identifying generic nudge (prefer omit detail).
   - Do not write the summary into public OutputPolicy text unless the student restates it.

## Acceptance criteria

- New session after an LTM topic exists → A2 system/user context includes that topic.
- Public turn must not leak DM-only continuity wording into the published body.
- A2 still proposes topics; LTM write path unchanged.
- Unit test: continuity injected; unit test: DM continuity omitted or redacted on public
  turn.
- Optional smoke: student asks theory day 1 → day 2 follow-up from A4 and A2 both refer
  to the same topic family.

## Notes

- Start minimal (topic only). Richer “stuck/progress” state is optional later; do not
  block this item on expanding LTM schema.
- This is the highest product leverage of the five.

---

# 2 — Honest citations · HIGH · M

## Problem

A2’s contract is: answer **only** from retrieved KB extracts and cite what you used.
Deterministic checks already enforce `used ⊆ retrieved` indices.

But if the model returns an empty `used` (or unusable indices),
[`_cited_materials`](../src/discord_bot/graph/agents/a2_tutor/nodes.py) **falls back to
citing every retrieved material**. That publishes a footer like
`Fuente: KB Store / A, B, C` even when the draft only leaned on A — or worse, when the
model hedged without grounding.

Separately, when the vector index is down, retrieval often fails closed even if KB Store
still has canonical rows (see gap-1 **4.1**). Students experience “no material” while
teachers believe material is loaded. Both issues erode the same trust surface: provenance.

## Why this is transversal

Affects A2 critique/finalize, OutputPolicy-visible footers, teacher confidence in A6
ingest, and demo narratives about “grounded tutoring.”

## Change

**Citation honesty (this ticket’s core):**

1. If `used` is empty after critique/revise → **do not** cite-all.
   Prefer: force one revise that must fill `used`, or finalize with **no citation footer**
   plus a soft “sin cita puntual” path, or fail closed to `UNAVAILABLE` / handoff when
   assistance required grounding.
2. Pick one product rule and document it in `docs/agents.md` / critical-flows:
   - **Strict (recommended for defense):** empty `used` after revise → unavailable or
     “no pude anclar en el material”.
   - **Lenient:** empty `used` → answer without fuente line (never invent a fuente list).
3. Add a unit test that fails if empty `used` produces a multi-material footer.

**Retrieval degradation (pair with gap-1 4.1 or land together):**

4. When vector/embedding is unavailable but KB has rows, fall back to deterministic
   selection (evaluable `source_label` preload and/or bounded listing). Citations still
   ⊆ actually provided materials.

## Acceptance criteria

- Empty `used` never yields “cite all retrieved” footers.
- Tests cover: nonempty `used` ⊆ materials; empty `used` follows the chosen rule.
- If 4.1 is included: vector stubbed down + KB rows present → A2 can still answer with
  honest citations from the fallback set.

## Status

**Done (strict rule):** empty / unusable `used` with retrieved material → one revise, then
`UNGROUNDED_BODY` (no `Fuente` inventada). `REFUSE_SOLUTION` may still answer without
citations. See `docs/agents.md` A2 + `test_empty_used_with_retrieved_materials_never_cites_all`.
KB vector fallback remains gap-1 **4.1**.

## Notes

- Do not weaken `draft_violates_assistance_mode` or admin-strip while doing this.
- Prefer fixing cite-all even if KB fallback slips to a follow-up PR.

---

# 3 — A1 as a real decomposer · MEDIUM · L

## Problem

On mixed intents, A1 correctly routes to multiple specialists in parallel (e.g. A3 + A2).
Each specialist receives the **full original message**, not a pedagogical span vs an
admin span.

Specialists compensate:

- A2: “answer only the pedagogical slice” + `strip_administrative_leakage`
- A3: “still read Config; don’t defer just because pedagogy is present”

That works often enough, but coordination is shallow: two agents re-interpret the same
blob, pay double token cost, and can still leak (A2 mentioning dates before strip; A3
dumping unrelated fields). The SMA story in defense (“descomposición del problema”) is
stronger if A1 actually emits sub-tasks with **own text**.

## Why this is transversal

Changes A1 structured output, turn_graph worker payloads, A2/A3 prompts (they can trust
the slice more), sticky `active_specialist` / dominant-intent rules, and tests for
scenario C (mixed queries).

## Change

1. Extend A1’s routing schema beyond `targets: list[specialist]`:
   - e.g. `sub_tasks: [{ specialist, text, intent_hint }]`
   - Heuristic path should also produce spans when regex hits are localized; if residue
     remains, LLM fills missing spans.
2. Turn graph: pass `sub_task.text` (not always the raw message) into each specialist
   `handle`.
3. Keep a safety valve: if span extraction fails, fall back to full message (current
   behavior) rather than dropping an intent.
4. Dominant sticky specialist remains pedagogical-preferring when both fire (existing
   rule), but document that sticky continuation still gets the **full** follow-up message
   (only the *initial* parallel fan-out is sliced).
5. Update A2/A3 prompts lightly: “the message is already scoped to your slice; do not
   apologize for missing the other part.”

## Acceptance criteria

- Mixed fixture (“¿Cuándo es el parcial? ¿Me explicás grafos?”) → A3 input lacks the
  theory ask (or clearly marked non-admin), A2 input lacks the date ask.
- Parallel publish still produces two fragments; no merged mega-reply.
- Fallback: undecomposable mix still routes both specialists with full text.
- Integration/unit tests for happy mix + fallback.

## Notes

- Do not require perfect NLP spans; contiguous verbatim substrings of the user message
  are enough (same discipline as A6 `source_fragment`).
- This item is larger than 1–2; schedule after memory + citations if time-boxed.

---

# 4 — Per-agent observability · MEDIUM · S/M

## Problem

The repo already names reasoning patterns per agent (Router, bounded ReAct, scheduled
draft, HITL, etc. in [`docs/agents.md`](../docs/agents.md)). For defense and ops, the
value is seeing **who acted, why, and what was shared** in one turn:

- A1 targets / boundary vs decomposition
- A2 search rounds, critique reason, `assistance_mode`, citation set
- A3 fields read / defer reason
- A4 eligibility skip reasons
- A5 axes / hostile
- A6 ops extracted / confirm outcome

If traces are incomplete, noisy, or unnamed, the multi-agent design looks like “one LLM
behind Discord” in live demo — even when the graph is correct.

## Why this is transversal

LangSmith / logging / graph node names / structured metadata on publishes; not a new
agent capability, but it multiplies the value of every other item.

## Change

1. Inventory current LangSmith (or equivalent) tags/node names for A1–A6 and turn_graph.
2. Ensure each specialist invocation records at least:
   - `agent_id`, `subject_id`, `origin_visibility`
   - routing reason (A1 targets / sticky / handoff)
   - key decision fields (mode, fields read, hostile, eligibility skip)
3. Name nodes for humans in demos: `a1_classify`, `a2_search_kb`, `a2_critique`,
   `a3_render`, `a4_eligibility`, etc. (match whatever already exists; fill holes).
4. Add a short `docs/` or defense appendix: “how to read one mixed turn in LangSmith”
   with a screenshot checklist (optional PDF-friendly markdown).
5. Avoid logging raw DM bodies or crisis trigger text into unrestricted sinks; use
   redaction / purpose tags where needed.

## Acceptance criteria

- One mixed student turn produces a readable trace that shows A1 → A2 and A3 as separate
  branches with distinct metadata.
- Sticky handoff turn shows direct specialist entry without A1 classify (when applicable).
- Docs note how to open the trace for defense Q&A.
- No new PII fields in logs beyond what product already allows.

## Status

**Done:** allowlisted metadata (`agent_id`, `routing_kind`, `specialist_targets`,
`citation_count`, `critique_passed`, `config_fields_read`, `feedback_axes`, `hostile`,
`eligible_count`); agent graphs renamed `a1_*`…`a5_*` / `a4_*`; walkthrough at
[`docs/langsmith-turn-walkthrough.md`](../docs/langsmith-turn-walkthrough.md).

## Notes

- Cheap relative to 3; high value before a live defense.
- Pair with a dry-run of the three CONSIGNA-style scenarios (code limit, admin limit,
  mixed) and save trace links.

---

# 5 — Less regex, more structured choice where it hurts · MEDIUM · M

## Problem

Several critical branches still rely on Spanish keyword lists:

- **A1** admin/tutor heuristics (`examen`, `código`, `fecha`, …) plus residue stripping
- **A3** personal-case patterns (`certificado`, `trámite`, …) and date-topic coupling
  (student said “recuperatorio” ⇒ published dates must mention it)

These are fast and testable, but they fail on paraphrase (“¿me corren el parcial?”,
“¿qué hago si falto por enfermedad?”) and accumulate language debt. Every new synonym is
another regex. Mixed with LLM routing, behavior becomes hard to explain: sometimes
heuristic wins, sometimes residue forces LLM, sometimes personal-case short-circuits.

The goal is not “delete all regex”; it is to use regex only as **hints**, and let
**structured model calls** own the ambiguous decisions — while keeping deterministic
*rendering* (especially A3 replies from Config).

## Why this is transversal

A1 classify quality, A3 defer vs answer, false OOD boundaries, and long-term maintenance
cost across languages/tono estudiantil.

## Change

Prioritize the painful sites first:

1. **A3 personal vs general:** replace or back the personal-case regex short-circuit with
   a tiny structured decision (`personal_case: bool`, `fields_to_read: [...]`,
   `defer_reason`) constrained so the **body is still rendered in code** from Config
   lookups — same as today, only the *choice* moves to the model when heuristics miss.
2. **A1 heuristics:** keep keyword fast-path when residue is empty; when residue is
   substantive, prefer full structured decompose (targets + spans from item 3) instead of
   unioning opaque keyword hits with a half LLM call.
3. **Date-topic rules:** either expand via structured “which date label is the student
   asking about?” matched against published lines, or document the regex set as an
   explicit allowlist with tests for known paraphrases you care about.
4. Add paraphrase fixtures to pytest so regressions are visible.

## Acceptance criteria

- At least one paraphrase that today false-defers or false-boundary is fixed with a
  structured path + test.
- A3 still never free-form invents dates/rules (deterministic render preserved).
- A1 empty-target OOD path remains for truly unsupported asks.
- Document in agents.md: “heuristics are hints; structured call owns ambiguity.”

## Notes

- Do this after or with item 3 if spans land — otherwise you teach the model to classify
  twice in different shapes.
- Resist unbounded ReAct here; forced structured output is enough.

---

# Tracking

| Item | Effort | Depends on | Pairs with |
| ---- | ------ | ---------- | ---------- |
| 1 Memory loop | M | — | A4 story; session_memory read path |
| 2 Honest citations | M | — | gap-1 **4.1** (KB fallback) |
| 3 A1 decomposer | L | nicer with 5 | Scenario C / mixed parallel publish |
| 4 Observability | S/M | — | Defense dry-run |
| 5 Less regex | M | better with 3 | A3 referral channel (optional sibling) |

### Optional siblings (not required for this ticket)

- A3 human referral from subject Config / registry (today hardcoded
  `A3_HUMAN_REFERRAL`).
- A2 second-pass `SafetyClassifier` (docs allow it; A5 already re-checks).
- A4 draft enrichment (topic + coarse state) once memory loop exists.
- Structured quiz mode for A2 — explicitly **out of scope** unless product reopens it;
  prompt-level quizzes remain acceptable.

### Done when

Items **1** and **2** are shipped with tests; **4** is good enough for a live defense
walkthrough; **3** and **5** are scheduled or explicitly deferred with a one-line note in
this file.
