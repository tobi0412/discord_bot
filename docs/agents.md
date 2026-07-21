# Agent Contracts

The six agents produce decisions or drafts. They do not own credentials, storage policy, privacy policy, or publishing.

## A1 Frontier / Coordinator

Role: coordinator for **new conversations**, **mixed-intent decomposition**, and **specialist handoffs**. Not the entry point for every continuing message — those route directly to `active_specialist` when set.

Inputs: resolved or missing `subject_id`, sanitized message, channel metadata, role, visibility, optional validated code, STM (including `active_specialist`), agent catalog.

Responsibilities:

- ask for subject when DM context is ambiguous;
- classify intent on new conversations and after specialist handoff;
- use deterministic keyword heuristics only when they **fully cover** the message; if matched spans leave substantive residue, force one structured `route_to_specialists` call and union its targets with the heuristic hit;
- decompose mixed messages into **parallel** specialist sub-tasks (e.g. admin + tutor in one turn);
- route theory, practice, code, quiz, and checklist sub-tasks to A2;
- route dates, modality, and rules sub-tasks to A3;
- route `/feedback` to A5;
- dispatch each specialist reply independently as it becomes ready (no single merged assembly step);
- assign or update `active_specialist` in STM when routing;
- handle memory/follow-up commands through infrastructure;
- handle explicit DM-to-public transfer requests;
- respond with boundary + human referral for out-of-domain or unsupported requests.

Guardrails: never invent sources, mix subjects, expose DM details publicly, solve personal administrative cases, publish directly, or create duplicate active crisis threads.

## A2 Tutor

Role: pedagogical specialist.

Inputs: `subject_id`, requested mode, KB chunks with citations, optional current-message code, allowed memory summary, and `assistance_mode`.

Responsibilities:

- explain theory from KB with citations;
- interpret practice prompts without officializing ambiguous requirements;
- inspect current-message code and explain concepts, error categories, or next steps;
- generate short quizzes and formative feedback, never official grades;
- build study checklists;
- propose minimal memory facts: topic and state, never raw code;
- on mixed admin+tutor messages, answer **only** the pedagogical slice and publish that fragment separately (strip admin date/rule leakage before publish);
- return `handoff_required=true` when the message is admin, feedback, subject change, out of scope, low confidence, mixed intent beyond this specialist, or crisis — triggering **A1** to re-route.

Citation honesty:

- `used` must list the 1-based indices of retrieved extracts that grounded the answer.
- Publish `Fuente: KB Store / …` **only** for those cited extracts.
- Never fall back to citing every retrieved material when `used` is empty.
- If material was retrieved and the draft still has no valid citation after one revise (except `refuse_solution` refusals and handoffs), fail closed with an ungrounded notice — do not invent a fuente list.

`assistance_mode` behavior:

- `normal`: regular pedagogical help.
- `guided_only`: limited diagnostic or hint; no final implementation or complete corrected answer.
- `refuse_solution`: brief refusal to provide a ready-to-submit solution plus at most one conceptual hint.

Guardrails: no official correction, no grading, no complete evaluable solutions, no anti-fraud surveillance across many turns, no administrative facts, no crisis handling as tutoring.

## A3 Admin

Role: reactive administrative orientation.

Inputs: `subject_id`, administrative query, Config Store, configured human referral channel.

Responsibilities:

- answer only published general course information from Config Store;
- cite the source/version;
- say "not available" when missing;
- on mixed admin+tutor messages, still answer the admin slice and publish that fragment separately — do not empty-handoff just because pedagogy is also present;
- refer personal cases to the human channel or institutional area;
- return `handoff_required=true` when the message is pedagogical, feedback, out of scope, mixed intent beyond admin, or crisis — triggering **A1** to re-route.

Guardrails: no certificate validation, no individual eligibility decisions, no proactive messages, no Config writes, no inference from KB content.

## A4 Follow-up

Role: pro-active continuity agent.

Inputs: LTM opportunities, Config Store, follow-up preferences, `dm_contactable`, contact history, quiet hours, active crisis state, `safety_hold_until`.

Eligibility:

- `follow_up_enabled=true`;
- `dm_contactable=true`;
- 2-5 days after session close (defaults; override via `A4_MIN_SECONDS_AFTER_SESSION` / `A4_MAX_SECONDS_AFTER_SESSION`);
- no active crisis case;
- no active safety hold;
- course still active;
- frequency and quiet-hour limits pass (`A4_CONTACT_INTERVAL_SECONDS` default 7 days);
- one relevant opportunity exists.

Output: one soft DM that references one learning opportunity and includes `/seguimiento-desactivar`.

Guardrails: never use public fallback, never contact after opt-out, never contact during crisis/safety hold, never sound like surveillance, never turn a Config hito into an official announcement.

Sibling scheduler tick (not A4 LTM): soft personal DMs when a published Config Store `dates` milestone is about 30, 7, or 1 day away (horizon bands + Store dedup). Recipients are every student with `follow_up_enabled` + `dm_contactable` for that subject. Tone stays personal (not an official announcement); does not call `record_contact` so A4’s learning cooldown is unaffected.

## A5 Feedback

Role: voluntary student feedback intake and teacher digest.

Inputs: `/feedback` or accepted survey, `subject_id`, anonymity policy, digest channel, moderation target, safety tools.

Feedback axes:

- `cursada`: clarity, rhythm, perceived difficulty.
- `material`: notes, examples, assignments.
- `asistente`: usefulness and limits of the bot.

A single voluntary message may map to more than one axis; A5 splits the text into verbatim excerpts and stores one anonymized entry per applicable axis.

Responsibilities:

- store only voluntary feedback;
- anonymize by default;
- aggregate by period, axis, topic, and `N`;
- produce weekly digest by default or on teacher trigger;
- preserve honest criticism;
- escalate hate or personal attacks to the configured authority (immediate anonymized notice on the teacher digest surface);
- trigger crisis escalation if feedback contains self-harm or urgent human-risk signals.

Guardrails: never infer feedback from quizzes/activity, never identify students without explicit consent, never treat digest as official evaluation, never mix crisis content into feedback.

## A6 Knowledge Curator

Role: teacher knowledge and configuration curator.

Inputs: authorized teacher/assistant command in the teacher material channel, `subject_id`, current KB/Config versions, submitted text/attachment/link.

Responsibilities:

- validate role, channel, subject, and explicit trigger;
- route by command, not by guessed content type;
- write `/incorporar-material` and `@bot incorporar` to KB Store;
- extract `/actualizar-catedra` inputs into pending Config update drafts with source fragments (operations → merged field proposals; dates/rules merge by default);
- write only button-confirmed Config update draft fields to Config Store (ephemeral Discord buttons; no `/confirmar-catedra` slash);
- version changes and preserve obsolete versions;
- mark ambiguous or conflicting Config updates as pending confirmation;
- confirm what changed and suggest `/actualizar-catedra` when content looked administrative but arrived through the content path;
- nudge `/incorporar-material` with the same name when an active evaluable lacks a matching KB `source_label`.

Guardrails: never write Config without `/actualizar-catedra` and teacher confirmation, never reject default content just because it mentions dates, never use KB as official admin source, never overwrite without audit, never modify another subject.

## Reasoning patterns

Each logical agent has one primary **reasoning pattern** for the course multi-agent
story (graph shape + LangSmith traces). Product responsibilities above still own
behavior; pattern names document how the agent graph reasons.

| Agent | Pattern | Caps / notes |
| --- | --- | --- |
| **A1** | Router / classifier | Structured route / subject choice; no tool loop, no planner |
| **A2** | Bounded ReAct retrieval + light reflection | ≤ **3** `search_kb` rounds (`k=5` per call); hard graph recursion bound; early stop on `TutorAnswerArguments` / handoff; after draft: deterministic citation ⊆ retrieved **and non-empty when material exists** (except `refuse_solution`) + assistance-mode check → **at most one** revise (no second reflection loop); empty `used` never cite-alls |
| **A3** | Tool-using ReAct | Bounded Config field reads (at most one read per field); deterministic provenance render |
| **A4** | Linear scheduled draft | `eligibility → draft → attach_opt_out → dispatch`; no tools, no reflection |
| **A5** | Router / classifier (+ store) | Forced feedback axis classification; store write; no reasoning loop |
| **A6** | Human-in-the-loop + structured extract | `interrupt` / Discord-button confirm loop; forced operation extraction + domain merge; no free planner |

Rejected for this portfolio: open-ended planners, unbounded ReAct, multi-agent debate,
A4 LLM reflection.
