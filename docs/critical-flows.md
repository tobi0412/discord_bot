# Critical Flows

## Standard Student Turn

1. Gateway receives an explicit mention, slash command, or DM.
2. `AuthRoleCheck`, `SubjectRouter`, and optional `InputExtractor` prepare role, subject, visibility, and current-message code.
   - In ambiguous DMs, the gateway prompts for a subject before `student_turn`; a valid choice binds the subject and replays the original message.
   - If a DM has no eligible subject, the gateway may send a minimal routing-help DM and stops before agent work or memory writes.
   - `/cambiar-materia` (DM-only) is a separate control path: it re-validates eligibility, overwrites the Store-backed DM subject binding, replies ephemerally, and never enters `student_turn`. The next DM turn reads that binding through `SubjectRouter`; when a `guild_id` is present, guild routing still wins and the DM binding is ignored. Precedence is on the *next* DM (binding overwrite), not via `switched_subject_id`.
3. The same inbound event forks into **two independent branches** that run in parallel on the prepared `turn_context`:
   - **`safety_monitor`:** `SafetyClassifier` assigns `crisis_level` on every inbound student message. If risk requires escalation, `crisis_escalation` runs on this branch independently of agent work.
   - **`agent_routing`:** routes the message to A1 or a specialist (see Agent Routing below).
4. Each specialist produces a reply fragment. For practice/code sub-tasks, `OutputPolicy` assigns `assistance_mode` before that fragment publishes.
5. `OutputPolicy` validates each fragment's privacy and pedagogical limits.
6. `OutboundDispatcher` publishes each approved fragment to Discord as ready (faster specialists may publish before slower ones) and records delivery status.

## Agent Routing

Routing runs on the **`agent_routing`** branch only. Both branches run independently; when crisis levels require it, **`OutputPolicy`** blocks substantive specialist publishes for that turn (crisis support still publishes from **`safety_monitor`**).

**New conversation** (no `active_specialist` in STM — e.g. first message in a session, or session reopened after inactivity timeout):

- Route to **A1**.
- A1 classifies intent, may decompose mixed messages into parallel specialist sub-tasks, and assigns `active_specialist` when routing.

**Continuing conversation** (`active_specialist` is set in STM — A2, A3, or A5):

- Route **directly** to that specialist with the full current message.
- If the specialist determines the message is not its domain, it returns `handoff_required=true` without publishing (or with a minimal handoff stub) and **A1** re-routes to the appropriate agent(s).
- On successful handle, the specialist updates `active_specialist` to itself.

**A1 handoff and mixed intent:**

- A1 may dispatch **multiple specialists in parallel** when one message contains several intents (e.g. exam date + exercise help → A3 and A2 concurrently).
- Each specialist publishes its own fragment when ready; A1 does not merge replies.
- After a parallel dispatch, A1 sets `active_specialist` to the specialist tied to the **dominant intent** (pedagogical sub-task preferred over admin when both exist).

## Code And Evaluables

Accepted code inputs:

- fenced code block in the current directed message;
- UTF-8 textual attachment in the current directed message, limited to a
  conservative source/text extension allowlist;
- at most 64 KiB of extracted code across all blocks and attachments in one
  message.

Not accepted in the base flow:

- screenshots, links to previous messages, non-text binaries, or oversized/unreadable files.

Policy:

- `normal`: non-evaluable practice; A2 may explain, diagnose, and suggest next steps.
- `guided_only`: active evaluable with partial doubt; A2 may give hints or error categories, not final code.
- `refuse_solution`: request for ready-to-submit answer; A2 refuses briefly and gives only minimal conceptual guidance.

Do not persist raw code. Store only minimal facts such as topic, state, and difficulty category.
`InputExtractor` replaces extracted code in routing text with a content-free marker and
passes the code to A2 only as per-turn runtime context. Unsupported, oversized,
unreadable, empty, or malformed code input stops before agent work and receives a
deterministic non-substantive notice. It still enters `student_turn`: `safety_monitor`
runs, specialist routing is skipped, and the notice must pass `OutputPolicy` before
`OutboundDispatcher`.
When a DM still needs subject disambiguation, code is not copied into the pre-subject
buffer: the student is asked to bind a subject and resend it. Ambiguous DMs present a
Discord select menu of eligible subjects (typed replies still fall back to A1
interpretation for in-flight prompts); picking one binds the subject and replays the
buffered original message.

## Administrative Questions

A3 answers only from Config Store.

For personal cases such as sickness, certificates, exceptions, enrollment, or procedures, A3 may state the published general rule and must refer the student to the configured human/institutional channel. It must not decide whether the individual qualifies.

If Config Store lacks a source, say that the information is not available and refer to humans. Do not infer dates or rules from KB content.

## Mixed Questions

When a **new conversation** reaches A1, or when a continuing specialist hands off with mixed intent, A1 decomposes the message into parallel specialist sub-tasks.

Example: *"¿Cuándo es el examen? ¿Me ayudás con este ejercicio?"* → A1 routes admin sub-task to **A3** and pedagogical sub-task to **A2** in parallel. A3 publishes exam dates from Config when ready; `OutputPolicy` assigns code mode for A2; A2 explains the exercise in a separate Discord message when ready. On the public student surface, each fragment is reply-referenced to the student's original message so the two publishes stay grouped under one question. A1 does not assemble a single merged reply.

On a **continuing conversation** routed directly to one specialist, a single-intent follow-up stays with that specialist. If the student mixes intents in one message, the active specialist returns `handoff_required=true` and A1 decomposes as above.

Specialists may return `handoff_required=true` when the fragment belongs to another agent, is out of scope, or needs crisis handling.

If order matters, subject resolution comes before agent routing; crisis escalation on the safety branch overrides unpublished agent work.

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

Config date soft reminders (sibling of A4, same scheduler tick): when a published Config Store `dates` line resolves to a calendar milestone about 30, 7, or 1 day away (horizon bands with catch-up; Store dedup), send one soft personal DM to every student with `follow_up_enabled` and `dm_contactable` for that subject. Quiet hours, active crisis, and `safety_hold_until` still block. Calendar day uses the subject's `course_timezone`. Message attributes Config Store and is explicitly not an official announcement. Dedup is per `(user, subject, label, horizon, event_date)`; these sends do not update `last_contact_at`.

## Feedback To Teachers

Feedback starts only through `/feedback` or an accepted optional survey. A5 classifies each message into one or more of `cursada`, `material`, and `asistente` (multi-axis when the text covers more than one category). Each applicable axis stores one anonymized entry with a verbatim excerpt for that axis alone — not the full multi-topic message.

Default anonymity is anonymous. Pseudonymous or identified feedback requires explicit student consent and course configuration.

Teacher digests contain period, sample size, anonymity mode, aggregate axes, and anonymized comments. Digests run on a weekly schedule per subject and on teacher trigger; publication is not gated on a minimum sample size. They publish as a Discord embed (period title, per-axis fields, moderation footer when hostile entries were excluded) with a plain-text body fallback. They do not include quiz results, inferred activity, raw private conversations, or crisis content.

Hate or personal attacks are flagged `hostile`, excluded from ordinary digest quotes, and escalated immediately to the configured authority: an anonymized moderation notice on the teacher digest surface (`bot-feedback-docente`) via `OutboundDispatcher`. The student identity is not included. Honest criticism is preserved and aggregated.

## Teacher Updates

Content path: `/incorporar-material` or `@bot incorporar` validates teacher authority, versions material into KB, indexes rebuildable chunks for semantic retrieval when the vector index is configured, and may suggest `/actualizar-catedra` when the content looks administrative. KB Store remains canonical for text and citations if indexing is unavailable.

Config path: `/actualizar-catedra` validates teacher authority and registered surface, classifies teacher intent into typed operations (activate/deactivate evaluable, add date, update rules/modality), merges `dates`/`rules` against published Config (full replace only on explicit request), and creates a pending Config update draft only for fields touched by those operations. The teacher reviews an ephemeral Spanish preview with Discord buttons (confirm one block, confirm all, or cancel); `/confirmar-catedra` is not registered. Confirmation revalidates authority and subject, expires after 24 hours, preserves version history, and publishes only confirmed fields to Config Store for A3 and `OutputPolicy`. `active_evaluables` publishes as a complete list after add/remove ops. If the currently published field changed since draft creation, that field is not published and must be re-reviewed. When activating an evaluable, the preview nudges `/incorporar-material` with the same `source_label` if KB has no matching material.

Tutoring bridge: when a student asks about an active assignment consigna, A2 reads published `active_evaluables` and deterministically preloads KB materials whose `source_label` matches the resolved label (case-insensitive). Semantic `search_kb` may complement but does not replace that lookup. Missing label alignment fails closed with a clear message (no free search over class notes that turn); multiple active evaluables with a vague ask require disambiguation.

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

1. **`safety_monitor`** runs `SafetyClassifier` on every inbound student message **in parallel** with **`agent_routing`**; A2/A5 may re-check safety on their sub-tasks as a second barrier.
2. For self-harm/risk levels, **`crisis_escalation`** runs on the safety branch. **`OutputPolicy`** blocks substantive specialist publishes for that turn; crisis support still publishes. Already-published fragments are not rolled back.
3. `CrisisCaseStore` searches active case by `user_id + subject_id`.
4. If active case exists, update the same teacher crisis thread using the stored `crisis_thread_ref`; do not create duplicates.
5. If none exists, `CrisisEscalationProtocol` creates a private teacher crisis thread and stores the returned `crisis_thread_ref` on the crisis case.
6. The initial crisis package includes user, subject, origin, timestamps, level, trigger message, bot response, and the current student-bot session transcript.
7. The bot sends a brief non-diagnostic support message telling the student to contact a trusted person and institution/emergency resources. Faculty-wide defaults apply; per-subject overrides may refine well-being contacts at course onboarding.
8. Teachers may request full same-subject DM history from the active crisis thread with the **Ampliar historial DM** button (text fallback: `@bot ampliar-historial-dm`). The bot fetches the bot-student DM history on demand from Discord, posts the result back into the same thread as messages or a text attachment, and records a crisis-purpose access audit without storing a duplicate transcript archive.
9. Teachers may close the active case from the same crisis thread with the **Cerrar caso** button after an ephemeral confirm step (text fallback: `@bot cerrar-caso`). The close is audited and stamps `safety_hold_until`; A4 remains paused until that hold expires.
10. Teachers escalate to psychology, student well-being, or the institutional procedure.
11. A4 follow-up is paused while the case is `open`, `acknowledged`, or `escalated_to_psychology`.

Crisis data is not ordinary memory, not feedback, not digest material, and not used for academic evaluation.

## Failure And Degradation

Specialist outages degrade only their capability where possible: A2 pedagogical help, A3 admin, A4 follow-up, A5 feedback, A6 new updates. Existing confirmed sources remain usable. MemoryStore outages remove personalization/follow-up.

On multi-agent student turns, each specialist reply is independent: a successful fragment may still publish if another sub-task fails. `OutputPolicy` or `OutboundDispatcher` failures on a given fragment fail closed for that publish only. A **`safety_monitor`** outage, or `CrisisEscalationProtocol` outage during crisis handling, fails closed for the whole turn (no substantive agent publishes; hard fail-closed still sends a fixed non-LLM try-again line).
