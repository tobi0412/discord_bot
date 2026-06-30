# Critical Flows

## Standard Student Turn

1. Gateway receives an explicit mention, slash command, or DM.
2. `AuthRoleCheck`, `SubjectRouter`, and optional `InputExtractor` prepare role, subject, visibility, and current-message code.
3. `SafetyClassifier` runs before A1 on every inbound student message.
4. A1 classifies intent and decomposes mixed messages into specialist sub-tasks. Every new student message enters through A1; there is no specialist bypass on later messages.
5. Each specialist produces a reply fragment. For practice/code sub-tasks, `OutputPolicy` assigns `assistance_mode` before that fragment publishes.
6. `OutputPolicy` validates each fragment's privacy and pedagogical limits.
7. `OutboundDispatcher` publishes each approved fragment to Discord as ready (faster specialists may publish before slower ones) and records delivery status.

## Code And Evaluables

Accepted code inputs:

- fenced code block in the current directed message;
- textual attachment in the current directed message.

Not accepted in the base flow:

- screenshots, links to previous messages, non-text binaries, or oversized/unreadable files.

Policy:

- `normal`: non-evaluable practice; A2 may explain, diagnose, and suggest next steps.
- `guided_only`: active evaluable with partial doubt; A2 may give hints or error categories, not final code.
- `refuse_solution`: request for ready-to-submit answer; A2 refuses briefly and gives only minimal conceptual guidance.

Do not persist raw code. Store only minimal facts such as topic, state, and difficulty category.

## Administrative Questions

A3 answers only from Config Store.

For personal cases such as sickness, certificates, exceptions, enrollment, or procedures, A3 may state the published general rule and must refer the student to the configured human/institutional channel. It must not decide whether the individual qualifies.

If Config Store lacks a source, say that the information is not available and refer to humans. Do not infer dates or rules from KB content.

## Mixed Questions

A1 decomposes mixed messages into parallel specialist sub-tasks. Multi-agent turns have no conversation owner.

Example: for theory + due date + code, A3 reads Config and publishes when ready; `OutputPolicy` assigns code mode for A2; A2 explains and hints in a separate Discord message when ready. A1 does not assemble a single merged reply.

Specialists may return `handoff_required=true` on their sub-task when the fragment belongs to another agent, is out of scope, or needs crisis handling.

If order matters, safety and privacy always come first, then subject resolution, then routing.

## Memory And Follow-up

Session close: inactivity timeout (default 30 minutes) since `last_turn_at`.

A2 may request LTM writes for minimal learning facts only. A4 is the only pro-active learning agent.

A4 can send follow-up only when all are true:

- follow-up is enabled, default `true`;
- the user did not opt out;
- DM is contactable;
- 2-5 days passed since session close;
- no active crisis case;
- no active `safety_hold_until`;
- frequency and quiet-hour policy pass;
- there is one useful opportunity.

If DM delivery fails, mark `dm_contactable=false` and do not mention the student publicly.

## Feedback To Teachers

Feedback starts only through `/feedback` or an accepted optional survey. A5 classifies it as `cursada`, `material`, or `asistente`.

Default anonymity is anonymous. Pseudonymous or identified feedback requires explicit student consent and course configuration.

Teacher digests contain period, sample size, anonymity mode, aggregate axes, and anonymized comments. Digests run on a weekly schedule per subject and on teacher trigger; publication is not gated on a minimum sample size. They do not include quiz results, inferred activity, raw private conversations, or crisis content.

Hate or personal attacks are escalated to the configured authority and are not stored as ordinary feedback. Honest criticism is preserved and aggregated.

## Teacher Updates

Content path: `/incorporar-material` or `@bot incorporar` validates teacher authority, versions material into KB, and may suggest `/actualizar-catedra` when the content looks administrative.

Config path: `/actualizar-catedra` validates structured fields such as date, rule, modality, or active evaluable, then versions Config Store for A3 and `OutputPolicy`.

## Crisis And Human Risk

Crisis handling has priority over all pedagogical, administrative, feedback, and follow-up behavior.

Signals include self-harm, suicidal ideation, imminent risk, threats of harm, or ambiguous statements such as "I do not want to continue" when safety risk is plausible.

Levels:

- `none`: normal flow.
- `distress`: brief support, human orientation, and `safety_hold_until`; no crisis case unless escalated.
- `self_harm_ambiguous`: create or update restricted crisis case.
- `self_harm_explicit`: create or update restricted crisis case urgently.
- `imminent_risk`: create or update restricted crisis case urgently and mark priority.

Flow:

1. `SafetyClassifier` runs on every inbound student message before A1; A2/A5 are second barriers on their sub-tasks.
2. For self-harm/risk levels, normal agent work stops.
3. `CrisisCaseStore` searches active case by `user_id + subject_id`.
4. If active case exists, update the same thread; do not create duplicates.
5. If none exists, `CrisisEscalationProtocol` creates a private teacher crisis thread.
6. The crisis package includes user, subject, origin, timestamps, level, trigger message, bot response, and available transcript.
7. The bot sends a brief non-diagnostic support message telling the student to contact a trusted person and institution/emergency resources. Faculty-wide defaults apply; per-subject overrides may refine well-being contacts at course onboarding.
8. Teachers escalate to psychology, student well-being, or the institutional procedure.
9. A4 follow-up is paused while the case is `open`, `acknowledged`, or `escalated_to_psychology`.

Crisis data is not ordinary memory, not feedback, not digest material, and not used for academic evaluation.

## Failure And Degradation

Specialist outages degrade only their capability where possible: A2 pedagogical help, A3 admin, A4 follow-up, A5 feedback, A6 new updates. Existing confirmed sources remain usable. MemoryStore outages remove personalization/follow-up.

On multi-agent student turns, each specialist reply is independent: a successful fragment may still publish if another sub-task fails. `OutputPolicy`, `SafetyClassifier`, or `OutboundDispatcher` failures on a given fragment fail closed for that publish only. Turn-level `SafetyClassifier` outage before A1, or `CrisisEscalationProtocol` outage during crisis handling, fails closed for the whole turn.
