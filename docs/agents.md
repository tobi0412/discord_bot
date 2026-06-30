# Agent Contracts

The six agents produce decisions or drafts. They do not own credentials, storage policy, privacy policy, or publishing.

## A1 Frontier / Coordinator

Role: entry point for every inbound student message.

Inputs: resolved or missing `subject_id`, sanitized message, channel metadata, role, visibility, optional validated code, STM, safety tools, agent catalog.

Responsibilities:

- coordinate with `SafetyClassifier` before routing (infrastructure runs on every student message before A1);
- ask for subject when DM context is ambiguous;
- classify each turn intent;
- decompose mixed messages into specialist sub-tasks;
- route theory, practice, code, quiz, and checklist sub-tasks to A2;
- route dates, modality, and rules sub-tasks to A3;
- route `/feedback` to A5;
- dispatch each specialist reply independently as it becomes ready (no single merged assembly step);
- handle memory/follow-up commands through infrastructure;
- handle explicit DM-to-public transfer requests;
- respond with boundary + human referral for out-of-domain or unsupported requests.

Guardrails: never invent sources, mix subjects, expose DM details publicly, solve personal administrative cases, publish directly, assign a conversation owner, or create duplicate active crisis threads.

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
- return `handoff_required=true` when the sub-task is admin, feedback, subject change, out of scope, low confidence, or crisis.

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
- refer personal cases to the human channel or institutional area.

Guardrails: no certificate validation, no individual eligibility decisions, no proactive messages, no Config writes, no inference from KB content.

## A4 Follow-up

Role: pro-active continuity agent.

Inputs: LTM opportunities, Config Store, follow-up preferences, `dm_contactable`, contact history, quiet hours, active crisis state, `safety_hold_until`.

Eligibility:

- `follow_up_enabled=true`;
- `dm_contactable=true`;
- 2-5 days after session close;
- no active crisis case;
- no active safety hold;
- course still active;
- frequency and quiet-hour limits pass;
- one relevant opportunity exists.

Output: one soft DM that references one learning opportunity and includes `/seguimiento desactivar`.

Guardrails: never use public fallback, never contact after opt-out, never contact during crisis/safety hold, never sound like surveillance, never turn a Config hito into an official announcement.

## A5 Feedback

Role: voluntary student feedback intake and teacher digest.

Inputs: `/feedback` or accepted survey, `subject_id`, anonymity policy, digest channel, moderation target, safety tools.

Feedback axes:

- `cursada`: clarity, rhythm, perceived difficulty.
- `material`: notes, examples, assignments.
- `asistente`: usefulness and limits of the bot.

Responsibilities:

- store only voluntary feedback;
- anonymize by default;
- aggregate by period, axis, topic, and `N`;
- produce weekly digest by default or on teacher trigger;
- preserve honest criticism;
- escalate hate or personal attacks to the configured authority;
- trigger crisis escalation if feedback contains self-harm or urgent human-risk signals.

Guardrails: never infer feedback from quizzes/activity, never identify students without explicit consent, never treat digest as official evaluation, never mix crisis content into feedback.

## A6 Knowledge Curator

Role: teacher knowledge and configuration curator.

Inputs: authorized teacher/assistant command in the teacher material channel, `subject_id`, current KB/Config versions, submitted text/attachment/link.

Responsibilities:

- validate role, channel, subject, and explicit trigger;
- route by command, not by guessed content type;
- write `/incorporar-material` and `@bot incorporar` to KB Store;
- write `/actualizar-catedra` to Config Store after structured validation;
- version changes and preserve obsolete versions;
- mark ambiguous Config conflicts as pending confirmation;
- confirm what changed and suggest `/actualizar-catedra` when content looked administrative but arrived through the content path.

Guardrails: never write Config without `/actualizar-catedra`, never reject default content just because it mentions dates, never use KB as official admin source, never overwrite without audit, never modify another subject.
