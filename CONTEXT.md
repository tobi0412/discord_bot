# Discord Bot

Implementation vocabulary for this repo. Product goals, invariants, and agent contracts live in [`docs/README.md`](docs/README.md) and sibling files under `docs/` — read those for behavior; use this file for naming in code, tests, and issues.

## Partitioning

**subject_id**:
The tenant key for a course. One Discord guild maps to one subject. Every store partition, memory key, and turn context carries a `subject_id`.
_Avoid_: course_id, tenant_id, guild_id (guild_id is the Discord lookup input, not the domain partition key)

**user_id + subject_id**:
The composite key for student-scoped data (STM, LTM, crisis cases). Never read or write memory across this boundary.
_Avoid_: user-only keys for learning memory

## Routing

**guild_id**:
Discord lookup input for `SubjectRouter`. Maps to exactly one `subject_id` for in-guild turns (channels, threads, guild slash commands). When `guild_id` is present, DM-only inputs (`bound_subject_id`, `switched_subject_id`) are ignored.
_Avoid_: using guild_id as a store partition key, mixing DM binding into in-guild resolution

**dm_subject_binding**:
The `subject_id` in effect for a DM turn when no guild is present. Resolved by valid `switched_subject_id` on the same turn, then valid `bound_subject_id` from open STM, then single-candidate silent resolve or disambiguation prompt; a valid disambiguation choice materializes as STM for the chosen subject and clears the pre-subject buffer. A binding not in the student's current eligible subjects is ignored and resolution falls through to the next step.
_Avoid_: last_guild, implicit guess from message text, trusting stale bindings

**dm_subject_candidates**:
Subjects a student may choose among in a DM disambiguation prompt. Mutual guilds with the bot, mapped via `subject_registry`, filtered to rows where the user has `student_role_id`. When exactly one candidate remains after binding/switch checks, `SubjectRouter` resolves silently; prompting applies only when zero or multiple candidates remain. Candidate lists are returned in stable sorted order by `subject_id`.
_Avoid_: all mutual guilds, enrollment table, prompting when only one candidate, non-deterministic list order

**discord_membership_reader**:
Port that answers dynamic Discord membership and role questions for a user in registered guilds. It is separate from `subject_registry` because Discord remains the source of truth for whether a user currently belongs to a guild and has `student_role_id`.
_Avoid_: persisting student membership in `subject_registry`, stale enrollment projections for routing

**dm_subject_candidate_resolver**:
Composition of `subject_registry` plus `discord_membership_reader` that returns DM-eligible subjects for a user. It filters registered subjects by current Discord guild membership and the registered `student_role_id`, then returns stable sorted `subject_id` values.
_Avoid_: Postgres-only DM eligibility, Discord-only subject guessing, user-provided subject lists

**dm_no_subject_prompt**:
Minimal DM-only routing help sent when a student DMs the bot but has zero eligible `dm_subject_candidates`. It is not a `student_turn`, does not invoke agents, and does not write STM/LTM because no `subject_id` has been resolved.
_Avoid_: silent drop, guessing a subject, storing pre-subject memory, running A1 without a subject

**dm_disambiguation_pending**:
Volatile pre-subject DM routing buffer keyed by `user_id` while the bot waits for the student to choose among multiple `dm_subject_candidates`. It stores the original DM message, the stable candidate list, and a short expiry across clarification retries; once a valid choice arrives (select menu or typed reply), the gateway binds that `subject_id` for the session and runs `student_turn` with the original message.
_Avoid_: requiring the student to repeat the question, storing pending DM content as LTM, running agents before the subject choice, accepting choices outside the candidate list

**dm_subject_picker**:
Discord select menu on the pre-subject DM prompt. Select `value` is the candidate `subject_id`; pending state is looked up by `user_id` (+ candidate/TTL checks). Happy path binds and replays without an LLM call; typed replies keep `dm_subject_choice_interpretation` as fallback. Dispatched via `OutboundDeliveryOptions.components` (`OutboundSelectMenu`).
_Avoid_: encoding the full candidate set in `custom_id`, importing `discord` in `domain/`, dropping the typed fallback, copying code into the pending buffer

**DmDisambiguationStore**:
Port for the pre-subject DM routing buffer keyed by `user_id`, separate from `MemoryStore` because no `subject_id` exists yet. It may store only `dm_disambiguation_pending` state and must expire or clear it before normal STM/LTM handling begins.
_Avoid_: putting pending DM routing state in `MemoryStore`, user-only learning memory, durable conversation storage

**dm_subject_choice_interpretation**:
A1-assisted pre-subject interpretation of a student's natural-language reply to a DM disambiguation prompt, constrained to the pending `dm_subject_candidates`. Kept as fallback beside `dm_subject_picker`. The interpreted choice is only a proposal; deterministic routing validates that it names exactly one eligible `subject_id` before binding.
_Avoid_: A1 inventing subjects, free-form course guessing, binding without candidate validation, routing a normal student turn before subject resolution

**subject_switch**:
Student slash command that sets or changes `dm_subject_binding`. Does not replace `SubjectRouter`; it writes — overwriting any prior value — the Store-backed `bound_subject_id` used on later DM turns, so the newly chosen subject takes precedence on the next DM turn by virtue of the overwrite. It validates the chosen subject against the student's current eligible subjects and rejects an ineligible or unknown target without writing LTM or session STM. It does not produce `switched_subject_id`, which remains a `SubjectRouter` precedence slot no live path drives.
_Avoid_: pinning a literal command name in the glossary (a Discord-registration detail), trusting ineligible switch targets, producing `switched_subject_id` from this command, running a `student_turn` before subject resolution, treating the binding as STM

**subject_registry**:
Bootstrap persistence mapping each `subject_id` to `guild_id`, fixed Discord surface channel IDs (public, material, digest, crisis), authorized role IDs (`student_role_id`, `teacher_role_id`, `assistant_role_id`), and per-subject schedule fields (`course_timezone`, `quiet_hours_start`, `quiet_hours_end`, digest day/hour). Ops-owned at course onboarding; not written by A6 Config pipeline.
_Avoid_: channel config in Config Store, env-only channel lists

**subject_registration**:
One complete row from `subject_registry` for a subject, including its display name, guild, registered Discord surfaces, authorized role IDs, and stored schedule fields. Runtime ports expose it read-only so routing, authorization, dispatch, and scheduling can share the same onboarding truth.
_Avoid_: partial channel maps, per-feature duplicated subject config, mutable agent-owned registration

**subject_display_name**:
Human-facing subject name stored in `subject_registration` for prompts, disambiguation, and teacher/student-facing labels. It is never the partition key; `subject_id` remains the internal store and routing key.
_Avoid_: showing only technical IDs to students, using display names as store keys, inferring names from guild names

**subject_schedule_utc**:
Operational schedule fields stored in `subject_registration` use UTC (`quiet_hours_start`, `quiet_hours_end`, `digest_hour`) so runtime scheduling does not depend on local timezone math. `course_timezone` may still be stored as course metadata for display or future human-facing configuration.
_Avoid_: local-time scheduler decisions, timezone-dependent DB values, per-adapter timezone conversion

**subject_registry_seed**:
Ops-owned bootstrap write path that creates or updates one complete `subject_registry` row before runtime uses it. Exposed as a CLI/composition-root concern backed by the persistence adapter, with JSON input as the primary path and flags allowed for local smoke usage; agents and Config Store do not own this write path.
_Avoid_: A6 onboarding writes, Config Store subject setup, mutating registry through student turns

**dynamic_subject_provisioning**:
Runtime onboarding path triggered when the bot joins a Discord guild. It discovers or creates the registered channel and role surfaces, writes one complete `subject_registration` through the subject registry writer, and leaves existing seed-based setup available as a manual/dev fallback. It is composition/infrastructure work, not A6 Config Store truth.
_Avoid_: agent-owned onboarding, subject setup in Config Store, processing student turns before registration exists

**guild_provisioning_blocked**:
Safe outcome when dynamic onboarding cannot discover or create required guild resources, usually due to missing Discord permissions or unavailable guild state. The bot may send a non-substantive setup note to an available setup channel through `OutboundDispatcher`, but must not run student agents for that guild.
_Avoid_: partial subject_registration, guessed channel IDs, silent student processing

**AuthRoleCheck**:
Infrastructure port that validates guild, `discord_surface`, and Discord role membership before `teacher_ingest` or other restricted flows. Uses role IDs from `subject_registry`.
_Avoid_: permission heuristics, LLM auth

**participant_role**:
Resolved role kind for the current turn after `AuthRoleCheck`: `student`, `teacher`, `assistant`, or `unknown`. Carried on `turn_context`; distinct from raw Discord role IDs in `subject_registry`.
_Avoid_: role_id, discord_role, member role string

**discord_surface**:
One of the five per-guild channel roles the bot recognizes: `student_public`, `teacher_material`, `teacher_digest`, `teacher_crisis`. DM is a visibility surface, not a registered channel.
_Avoid_: channel type, channel kind

**discord_snowflake_text**:
Discord guild, channel, and role IDs stored and passed as opaque strings. The bot compares and routes with them but does not do arithmetic or numeric range logic on them.
_Avoid_: integer snowflake math, SDK-specific ID objects in domain ports

## Layers and components

**Port**:
An interface in `domain/ports/` that `application` or `graph` depends on. Implemented by `adapters/` (I/O) or `infrastructure/` (deterministic port implementers that may call injected ports).
_Avoid_: adapter interface, repository (unless the port is explicitly a store)

**pure_domain_rule**:
Port-free deterministic logic in `domain/` (e.g. `config_update_extraction.py`, `kb_chunking.py`, `outbound_retry_eligibility.py`, `assistance_mode_rules.py`, `safety_phrase_floor.py`). Same inputs → same outputs; no port calls, I/O, or env reads. Port implementers in `infrastructure/` call these when already editing the area — no dedicated migration PR.
_Avoid_: utils folder, moving port implementers into domain, infrastructure collapse

**Adapter**:
Outer-layer implementation under `adapters/` — Discord SDK, SQLAlchemy stores, and OpenAI-compatible model clients (`ChatOpenAI` / `OpenAIEmbeddings` at the LiteLLM proxy) behind domain ports.
_Avoid_: driver, client wrapper (use the folder name)

**interaction_defer**:
Slash-command / button path only. Bot must call Discord's defer within ~3 seconds to say "still working"; Discord shows "Bot is thinking…", then the bot edits or sends the real reply when the pipeline finishes (may take many seconds).
_Avoid_: immediate empty reply, stub message, defer on @mentions (not supported)

**typing_indicator**:
Discord message path (mentions, DMs): channel typing while the pipeline runs. No defer available for plain messages.
_Avoid_: procesando message, fake ack

**public_mention_gateway**:
Discord message-event adapter for the first live public student surface. It accepts only human @bot mentions in the registered `student_public` channel for a registered guild, strips the bot mention before building `turn_context.message`, resolves `participant_role` for context only, shows `typing_indicator`, and invokes `student_turn` with `PublishTarget.surface(STUDENT_PUBLIC)`. It ignores unregistered guilds, wrong channels, bot-authored messages, empty sanitized messages, DMs, and slash commands in this slice.
_Avoid_: direct channel send, message.reply, slash command handling, DM subject binding, responding from unregistered guilds

**student_message_gateway**:
Discord message-event adapter for live student messages, covering registered public @mentions and one-to-one DMs. It builds the correct `origin_visibility`, subject resolution, `PublishTarget`, typing indicator, and `TurnContext` before invoking student routing; DM disambiguation happens here before normal `student_turn`. It may own an internal DM message path collaborator; that collaborator is not a second live Discord adapter.
_Avoid_: peer DM gateway at composition root, separate public/DM gateway drift, agent-owned Discord writes, bypassing `SubjectRouter`, building DM turns without privacy metadata

**slash_command_ingress**:
The single Discord adapter for slash commands — defer, resolve guild→subject, invoke the domain port, ephemeral reply. Owns student commands (follow-up, memory, feedback) and all slash registration; delegates teacher channel validation and DM subject-switch binding to their dedicated gateways.
_Avoid_: follow_up_command_gateway, memory_command_gateway, feedback_command_gateway, teacher_slash_commands, per-command gateway files, duplicating subject lookup in each handler, routing slash through student_message_gateway

**dm_message_path**:
The DM-only handling owned inside `student_message_gateway` — pre-subject disambiguation, subject binding, optional traced transfer, then DM `student_turn`. Same privacy and `TurnContext` rules as the parent adapter; not an independent message ingress.
_Avoid_: DmMessageGateway as a peer of student_message_gateway, dual Discord message adapters

**runtime_deployment**:
Single long-running process (bot + in-process `Scheduler`) in prod; Postgres is the primary external service and hosts the v1 `VectorStore` through pgvector. Local/dev via Docker Compose uses Postgres with the same extension when semantic retrieval is enabled.
_Avoid_: split scheduler worker in v1, serverless gateway, separate vector DB in v1

**Infrastructure**:
Deterministic port implementers under `infrastructure/` — routing, safety, policy, scheduling. Framework-free (no `langgraph`/`langchain`). May call injected `domain` ports and `pure_domain_rule` helpers; not LLM agents.
_Avoid_: utils, helpers, pure rules that belong in `domain/`

**Graph (layer)**:
The `graph/` layer (ADR-0004 §3) — the LangGraph orchestration home for the agents (`graph/agents/`) and turn orchestration (`graph/pipeline/`, `graph/publishing/`). The only layer that may import `langgraph`/`langchain`; reaches deterministic rules through injected `domain` ports and never constructs the concrete checkpointer/store (that is `main`'s job).
_Avoid_: putting SDK-free use-cases here, importing `adapters`, building the Postgres saver/store in `graph/`

**Logical agent (A1–A6)**:
A concrete class in `graph/agents/`. Produces decisions or drafts; never writes to Discord or stores directly.
_Avoid_: port, service (in prose — "agent" or "A1" etc. is fine)

**agent_package**:
One directory `graph/agents/aN_<role>/` (e.g. `a1_coordinator`, `a2_tutor`) owning that logical agent's compiled graph, nodes, executed tools, prompts, and local state schemas (`graph.py`, `nodes.py`, `tools.py`, `prompts.py`, `state.py`, thin `__init__.py` facade).
_Avoid_: flat top-level agent module, prompts/tools inline across unrelated packages

**agent_graph**:
The compiled LangGraph `StateGraph` for one logical agent (A1–A6). Invoked via the agent facade (`handle`, A4 cycle, or A6 confirmation runner) — not collapsed into bare `turn_graph` callables.
_Avoid_: specialist as a single LLM call with no graph, collapsing nested A2/A3 graphs

**agent_reasoning_pattern**:
The named reasoning style documented for a logical agent: router/classifier, tool-using (ReAct-ish), retrieve-then-answer, reflection, planner, or human-in-the-loop. Product contracts in `docs/agents.md` still own behavior; the pattern name is how the graph is taught and traced.
_Avoid_: undefined “just call the LLM”, open-ended planner for every agent

**bounded_react_retrieval**:
A2’s retrieval loop: the model may call executed `search_kb` at most a fixed number of rounds (cap 3) before answering or handing off, enforced by the agent graph — not by hoping the model stops.
_Avoid_: unbounded tool loops, single-shot-only when multi-hop is enabled, multi-hop without a hard bound

**agent_prompt**:
Domain-level assembly object for LLM-backed agent calls (a pure port-free rule in `domain/`). It names the prompt areas the team uses in design discussions — role/persona, context, instruction, constraints/guardrails, output format, examples, and user input — before serializing them into chat-model messages in `graph/`. It is not teacher-configurable course content, not a domain port, and must not place raw prompt/completion text in LangSmith metadata.
_Avoid_: prompt template as product truth, LangChain prompt object in application, storing student input in static instructions

**specialist_agent_contract**:
Graph-layer protocol (`graph/agents/`) for executing specialist sub-tasks (`A2`, `A3`, `A5`) from the pipeline. It is not a domain port because logical agents are internal graph-layer classes, not external dependencies.
_Avoid_: domain agent port, external specialist adapter, agent repository

**specialist_unavailable_reply**:
Safe publishable fallback when A1 routes to a specialist that is not registered in the specialist registry (the reply constructor lives in `domain/`). It does not pretend to be a specialist answer and still passes through `OutputPolicy` and `OutboundDispatcher`.
_Avoid_: stub reply, fake specialist output, silent missing agent

**out_of_scope_handoff**:
Specialist result for a routed task that does not belong to that specialist. In the student turn pipeline, this clears `active_specialist` so the next turn re-enters A1 instead of staying attached to the wrong specialist.
_Avoid_: keep previous specialist, sticky wrong-agent routing

**Pipeline**:
Turn orchestration in `graph/pipeline/`. One module per major flow — not one per agent.
_Avoid_: handler, controller, use case

**langsmith_run_metadata**:
Minimal scalar metadata attached to LangGraph's automatically instrumented runs:
`user_id`, `subject_id`, `origin_visibility`, `assistance_mode`, `outcome`, and
`crisis_level`. Inputs and outputs are hidden globally by the LangSmith environment
configuration; message bodies, validated code, transcripts, exception text, and
arbitrary tags never belong in metadata.
_Avoid_: TraceRecorder port, JSONL spans, raw content metadata, per-flow tracing flags

**student_turn**:
Pipeline for inbound student interactions (public channel, DM, memory/follow-up slash commands). Discord ingress invokes it through **student_turn_handler** once `turn_context` and the publish target are known. After entry, forks in parallel into **`safety_monitor`** and **`agent_routing`**; may invoke `crisis_escalation` from the safety branch.
_Avoid_: message_handler, student_handler, turn_handler

**student_turn_handler**:
Callable seam from Discord ingress to **student_turn**. Takes `turn_context`, a publish target, and content-origin visibility; returns a turn outcome the gateway may inspect for side effects.
_Avoid_: PublicMentionTurnHandler, turn_handler

**safety_monitor**:
Parallel branch on every inbound student message. Runs `SafetyClassifier`; on risk, invokes `crisis_escalation`. Independent of **`agent_routing`**; substantive specialist publishes are blocked at **`OutputPolicy`** when crisis levels require it.
_Avoid_: pre-A1 gate, sequential safety block

**agent_routing**:
Parallel branch that routes to **A1** (new conversation / handoff) or **directly to `active_specialist`** (continuing conversation). Specialists hand off to A1 via `handoff_required`.
_Avoid_: a1_entry_every_turn, every message through A1

**turn_decomposition**:
A1 splits one inbound message into zero or more **`specialist_sub_task`** descriptors (e.g. A2 + A3) and may dispatch them **in parallel**. Each specialist publishes independently. Deterministic keyword heuristics may short-circuit classification only when they fully cover the message; substantive residue after stripping matched spans forces a structured LLM route and a union with the heuristic targets.
_Avoid_: heuristic short-circuit that drops uncovered clauses, silent single-specialist route on mixed turns
_Avoid_: merged answer, single bubble assembly

**specialist_sub_task**:
Routing descriptor from A1: target specialist (`a2`, `a3`, `a5`) plus the message span or intent slice to handle. Not a publishable reply — stub or real specialist work produces the `specialist_reply`.
_Avoid_: sub-task as final answer, A1-owned reply body

**active_specialist**:
STM field: `a2`, `a3`, or `a5`. When set, **`agent_routing`** sends the next message directly to that specialist; when unset, routes to A1. Updated by A1 on route or by the specialist after a successful handle. Cleared on session close.
_Avoid_: conversation_owner_agent (legacy name), sticky routing without handoff

**specialist_reply**:
One publishable fragment from one specialist sub-task, with a `body` for `OutputPolicy` and `OutboundDispatcher`. Each passes policy and dispatch independently when ready — no A1 assembly step. `body` may be empty when `handoff_required` routes without publishing. On mixed admin+tutor turns, A3 must still publish a Config Store (or not-published) fragment when admin signals are present; A2 must strip administrative leakage before publish so each agent keeps its own Discord message.
_Avoid_: composed_reply, merged answer, single bubble, A3 empty-handoff on mixed admin signals, A2 answering fechas/parciales from KB

**staggered_dispatch**:
Multi-agent turns may produce multiple Discord messages in completion order (faster specialist first). Each dispatch is its own policy-checked publish.
_Avoid_: wait-for-all, batch reply

**specialist_failure_isolation**:
On multi-agent turns, one specialist sub-task may fail while another still publishes after `OutputPolicy` approval. A **`safety_monitor`** outage fails the whole turn (no substantive agent publishes).
_Avoid_: all-or-nothing reply, rollback published fragments

**teacher_ingest**:
Pipeline for A6 `/incorporar-material`, `@bot incorporar`, `/actualizar-catedra` in the registered material channel.
_Avoid_: a6_pipeline, curator_handler

**teacher_ingest_request**:
Normalized teacher update input handed to `teacher_ingest` after Discord routing has resolved `subject_id`, `participant_role`, `discord_surface`, command name, and text content with optional source labels/fragments. Slash command registration, raw Discord interaction parsing, and binary attachment extraction are gateway or extractor concerns, not part of this request.
_Avoid_: raw interaction, slash command event, Discord command payload, attachment blob

**teacher_ingest_result**:
Application result from `teacher_ingest` for the teacher-facing gateway to publish through `OutboundDispatcher`. It is not a student `specialist_reply` and does not use `OutputPolicy`, but agents still never write to Discord directly.
_Avoid_: direct Discord reply, A6 send, policy-approved student reply

**feedback_intake**:
Pipeline for `/feedback` → A5 store and digest scheduling.
_Avoid_: survey_handler

**hostile_feedback_escalation**:
Immediate anonymized teacher notice when A5 classifies voluntary feedback as hate or personal attack. Publishes to the registered `teacher_digest` surface via `OutboundDispatcher`; does not use the crisis case/thread path and does not include `user_id`.
_Avoid_: crisis_escalation for ordinary hate, digest-only deferred moderation, identifying the student by default

**digest_schedule**:
Weekly automatic A5 digest per `subject_id` via `Scheduler`, plus on-demand teacher trigger. No minimum-sample gate in v1.
_Avoid_: feedback cron, digest_queue as public name

**follow_up_dispatch**:
Pipeline invoked by `Scheduler` (not Discord ingress). Runs A4 eligibility and dispatches one DM.
_Avoid_: a4_cron, proactive_handler

**date_reminder_cycle**:
Sibling `Scheduler` tick (after retention sweep, before A4). Soft personal DMs for published Config Store date milestones in ~30/7/1-day horizon bands (catch-up + Store dedup); recipients are `follow_up_enabled` + `dm_contactable`; does not call `record_contact`.
_Avoid_: folding into A4 LTM graph, official announcement wording, public-channel date blasts

**crisis_escalation**:
Pipeline shared by `student_turn` and `feedback_intake` when safety levels require a crisis case and teacher thread.
_Avoid_: safety_handler, emergency_flow

**turn_context**:
Shared builder that loads the sanitized inbound `message`, visibility, STM, and role checks before a pipeline runs agent work. Carries `subject_id` when resolved; `None` during DM disambiguation before a subject is chosen.
_Avoid_: request_context, TurnDTO

**current_message_code**:
Code extracted by `InputExtractor` only from fenced blocks or supported textual
attachments on the current directed student message. Routing sees a content-free
marker; A2 receives the validated code as per-turn runtime context. The code is never
part of STM, LTM, a specialist sub-task, or LangSmith run metadata.
_Avoid_: conversation code history, prior-message lookup, code memory, screenshot OCR

**input_extraction_rejection**:
Deterministic non-substantive outcome for unsupported, oversized, unreadable, empty,
malformed, or explicitly requested-but-missing `current_message_code`. It enters
`student_turn` so `safety_monitor` still runs, skips specialist work, and reaches
`OutboundDispatcher` only after `OutputPolicy` approval.
_Avoid_: parser exception, A2 attachment error, best-effort binary decoding

**Scheduler**:
Name for the in-process periodic driving adapter at `adapters/scheduler.py`; its domain-facing seams are `FollowUpCycleRunner` and `DigestBuilder`.
_Avoid_: infrastructure port, celery, separate worker

## Publishing and policy

**OutboundDispatcher**:
The only component that writes to Discord. All publishable output passes through it after `OutputPolicy` approval.
_Avoid_: discord client, bot.send, direct channel writes from agents

**discord_outbound_dispatcher**:
Adapter in `adapters/discord/` that implements `OutboundDispatcher` with `discord.py`. It maps domain `OutboundDeliveryOptions` (reply references, embeds including footer, select menus) to Discord send kwargs, resolves registered surfaces through `subject_registry`, resolves DMs through Discord users, and returns typed dispatch results instead of raising SDK exceptions. Invalid or rejected reply references soft-degrade: the fragment still publishes without a reference.
_Avoid_: gateway lifecycle inside dispatcher, application imports of `discord.py`, failing closed solely because a reply reference is missing

**reply_to_inbound_message**:
Opaque Discord message id carried on public `TurnContext` / turn-graph `Context` so student-turn fragments on `STUDENT_PUBLIC` set `OutboundDeliveryOptions.reply_to_message_id` and thread under the original @mention. DM publishes omit it.
_Avoid_: SDK types in `domain/`, reply refs on crisis/fail-closed/config notices, requiring a valid reference for delivery

**memory_confirm_buttons**:
Ephemeral Discord confirm/cancel for `/borrar-historial` and `/restablecer-perfil` before store mutation. Interaction-only (no `OutboundDispatcher` / `OutputPolicy`); mirrors the crisis close confirm idiom.
_Avoid_: mutating on slash invoke, dispatcher for confirm UI

**DigestPayload**:
Structured teacher digest from `DigestBuilder` / `FeedbackDigestService`: plain-text `body` plus `OutboundEmbed` (period title, framing description, per-axis fields, optional moderation footer). Used by `/digest-feedback` and the weekly scheduler.
_Avoid_: embed-only digests without text fallback, building embeds only on the slash path

**discord_cache_then_fetch**:
Lookup pattern used by `discord_outbound_dispatcher`: try Discord client cache first (`get_channel` / `get_user`), then fall back to API fetch (`fetch_channel` / `fetch_user`). A cache miss alone is not a delivery failure.
_Avoid_: treating cache miss as not found, fetch-only dispatch, raw channel IDs in application

**discord_delivery_reason**:
Stable internal reason string on `DeliveryFailed` outcomes. It describes the bot's delivery category (`invalid_discord_id`, `channel_not_found`, `dm_blocked_or_forbidden`, etc.) and never exposes raw `discord.py` exception text. A not-ready client is represented by `Unavailable`, not a delivery reason.
_Avoid_: leaking provider messages, localized SDK errors, exception class names as user-facing reasons

**OutputPolicy**:
Assigns `assistance_mode`, blocks over-help and privacy leaks. Must run before publish; if unavailable, fail closed. Deterministic: reads Config `active_evaluables` and solution-request patterns; A2 may request a stricter mode but cannot loosen policy. Evaluates `content_origin_visibility` against `publish_target` for privacy.
_Avoid_: content filter, moderation (crisis is separate)

**content_origin_visibility**:
Where the fragment body originated — `public` or `dm`. Passed to `OutputPolicy` separately from the inbound turn so cross-surface publish can be checked (e.g. DM-origin content must not reach a public guild surface).
_Avoid_: inferring origin only from `TurnContext.origin_visibility`

**publish_target**:
Where an approved fragment would be written — a registered `discord_surface`, DM, or explicit channel (controlled gateway replies). Privacy block applies when `content_origin_visibility` is `dm` and the target is a public guild surface, unless the request carries `traced_transfer` (explicit student `publicar:` command).
_Avoid_: channel_id as the policy key, merge target into `SpecialistReply`

**pre_subject_dm_publish**:
Narrow `OutboundDispatcher` exception for deterministic DM routing prompts before a `subject_id` exists, such as `dm_no_subject_prompt` or a disambiguation retry. It may use `subject_id=None` only with `PublishTarget.dm()` and must never publish substantive agent output or any public-surface message.
_Avoid_: nullable subject on public surfaces, OutputPolicy bypass for substantive replies, fake subject IDs, direct Discord sends

**output_policy_result**:
One of three outcomes for a single fragment: `Approved` (carries assigned `assistance_mode`), `Blocked` (carries a reason such as `privacy` or `pedagogical`), or `Unavailable` (fail closed — no publish).
_Avoid_: exceptions for expected blocks, boolean allow/deny

**outbound_dispatch_result**:
One of three outcomes for one dispatch attempt: `Delivered`, `DeliveryFailed` (carries reason), or `Unavailable` (fail closed).
_Avoid_: fire-and-forget dispatch, batch merge API

**guarded_publish**:
Deep publishing module for one publishable body: runs `OutputPolicy`, then `OutboundDispatcher` only on `Approved`. Callers supply `crisis_level` (safety classification stays upstream). Supports `traced_transfer` for explicit DM-to-public student quotes. Crisis/fail-closed bypasses and deterministic gateway replies stay outside this seam.
_Avoid_: student_turn, A1 assembly, batch publish helper, SafetyClassifier inside the ladder

**publish_fragment**:
Thin shim over `guarded_publish` for turn-graph `SpecialistReply` publishes; maps core result → `PublishFragmentResult` (including observability outcomes). Skips when `body` is empty / handoff-only.
_Avoid_: duplicating policy→dispatch logic, student_turn, A1 assembly

**assistance_mode_floor**:
Minimum strictness from Config `active_evaluables` (e.g. active TP → at least `guided_only`). `OutputPolicy` may raise to `refuse_solution`; never lower below the floor.
_Avoid_: help level from A2 alone, LLM policy

**assistance_mode_ladder**:
Strictness order for assignment: `normal` < `guided_only` < `refuse_solution`. Final mode is the maximum of floor, specialist request, and any solution-request bump.
_Avoid_: numeric levels, per-agent override below floor

**config_store_policy_dependency**:
`OutputPolicy` requires a successful Config Store read of `active_evaluables` to compute `assistance_mode_floor`. If the field is unavailable, policy returns `Unavailable` (fail closed).
_Avoid_: defaulting to `normal` on missing config, partial policy without floor

**crisis_publish_block**:
`OutputPolicy` returns `Blocked(CRISIS)` for `self_harm_ambiguous`, `self_harm_explicit`, and `imminent_risk` on that turn. `distress` does not block specialist publishes. `crisis_level` is passed on `OutputPolicyRequest` from **`safety_monitor`**.
_Avoid_: blocking at `distress`, orchestrator-only crisis skip without policy, rolling back already-delivered fragments

**pedagogical_publish_block**:
Post-draft rejection when fragment body violates assigned `assistance_mode`. The first implementation is deterministic and conservative: it blocks obvious ready-to-submit final answer/code phrases only after the final mode is at least `guided_only`; benign hints and refusal-with-one-hint replies still publish.
_Avoid_: body redaction, LLM grading, blocking normal conceptual explanations

**Fail closed**:
Any failure on the turn path routes to one `fail_closed` terminal — never a raised
exception, never a model-generated apology. Two kinds. **Hard**: the `SafetyClassifier`
is unavailable, or any node crashes unforeseeably — the turn saves no STM (the state is
not trusted) and publishes only a fixed non-LLM “try again” line via `OutboundDispatcher`
(no specialist / policy-approved body). **Soft**: `OutputPolicy` or `OutboundDispatcher`
is expectedly unavailable — the turn completes and saves STM, but nothing substantive is
published.
_Avoid_: graceful tutoring degradation, LLM fallback on hard fail, node raising to signal failure

**CrisisLevelLlm**:
Domain port for the ambiguous-case model leg of **`SafetyClassifier`**. Returns a typed `CrisisLevel` or `CrisisLevelUnavailable`; the adapter forces structured output (`level: CrisisLevel`) — never free-text JSON for the caller to parse. Remnant of the retired free-text `LLMClient` after agents moved to `graph/` chat models.
_Avoid_: LLMClient, json.loads of safety completions, putting LangChain in `infrastructure/`

**SafetyClassifier**:
Infrastructure port in `infrastructure/` — not logic inside the A1 agent class. Invoked by **`safety_monitor`** on every inbound student message, in parallel with **`agent_routing`**. Hybrid: definitive phrase rules skip the LLM; otherwise **`CrisisLevelLlm`** always assigns a level merged with the deterministic floor (raise-only). Returns `Unavailable` (fail closed) when the LLM leg cannot run.
_Avoid_: safety in A1, pre-router sequential gate, defaulting ambiguous to `none`

**safety_escalation_floor**:
Deterministic phrase rules that may only raise `crisis_level`, never lower an LLM classification. Used with LLM-on-ambiguous (implementation B).
_Avoid_: keyword blocklist as sole classifier

**specialist_handoff**:
When `active_specialist` receives a message outside its domain (or mixed intent), it returns `handoff_required=true` and **`agent_routing`** invokes A1 to re-route — including parallel dispatch when needed.
_Avoid_: a1_entry_every_turn, silent wrong-agent replies

**a1_boundary_reply**:
Fallback when A1 rules and the forced `route_to_specialists` call return no targets — one safe rephrase/ask-teacher descriptor, publishable after policy. Distinct from safety fail-closed.
_Avoid_: silent drop, default-to-A2 on routing ambiguity

## Memory and visibility

**STM**:
Volatile intra-session state (`subject_id` binding for DM, `active_intent`, `active_specialist`, routing hints, `last_turn_at`). Dies with the session.
_Avoid_: cache, short-term cache

**session_close**:
Canonical implementation name for the shared session-close unit (pointer delete + LTM close-fact). Invoked by **`session_lifecycle`**, not duplicated by callers. See [ADR-0004 §1](docs/adr/0004-langgraph-and-tool-calling.md#1-langgraph-owns-orchestration-persistence-tools-and-via-langsmith-tracing).
_Avoid_: separate sweep close path, course day, end_of_day, midnight rollover

**session_lifecycle**:
Choreography that loads the effective session pointer (reconcile checkpoint vs Store mirror), decides reuse-vs-open under **`session_inactivity_timeout`**, and runs **`session_close`** when expiry must take effect. Callers inspect or close-if-expired through this seam; they do not re-implement get→reconcile→resolve.
_Avoid_: copying idle-expiry recipe in turn/admin/sweep, folding policy into SessionMemory I/O

**retention_sweep**:
Canonical implementation name for scheduled orphan-session cleanup. See [ADR-0004 §1](docs/adr/0004-langgraph-and-tool-calling.md#1-langgraph-owns-orchestration-persistence-tools-and-via-langsmith-tracing).
_Avoid_: session reaper, cleanup cron

**session_inactivity_timeout**:
30 minutes since `last_turn_at`. Global default; not per-subject in v1.
_Avoid_: idle_ttl, session_ttl

**LTM**:
Minimal cross-session learning facts for continuity and follow-up. Partitioned by `user_id + subject_id`; no raw code or full transcripts by default.
_Avoid_: user profile, history table

**origin_visibility**:
`public` or `dm` — labels where a memory fact came from. DM-origin content must not leak to public output without an explicit traced transfer request.
_Avoid_: visibility flag, channel_type

**assistance_mode**:
`normal`, `guided_only`, or `refuse_solution` — assigned by `OutputPolicy` for pedagogical limits.
_Avoid_: help level, tutoring mode

## Stores

**KB Store**:
Versioned pedagogical material with citations. Written by A6 content pipeline; read by A2. Chunk text and citation metadata live here (Postgres).
_Avoid_: knowledge base table, docs store

**ltm_fact**:
Minimal cross-session learning fact — `topic` plus `session_closed_at`, partitioned by `user_id + subject_id`. Written when a session expires with a topic; read for new-session continuity and A4 follow-up opportunities; wiped by `/borrar-historial`.
_Avoid_: raw transcript rows, code snippets in memory, cross-subject facts

**dm_traced_transfer**:
Explicit student `publicar: <fragmento>` DM command publishing one quoted fragment to the subject's public channel with a visible attribution note. Safety-classified first (crisis levels never publish) and approved by `OutputPolicy` via `traced_transfer`; the only dm→public path.
_Avoid_: implicit transfers, paraphrased fragments, untraced publishes

**VectorStore**:
Port for semantic KB retrieval. Index only — embeddings keyed by `chunk_id` + `subject_id`; chunk text and citations remain in KB Store (Postgres). Backend for v1 is pgvector behind an adapter; Pinecone/Chroma are deferred until scale or operations justify a separate service.
_Avoid_: pinecone client in application, vectors as source of truth for text

**kb_chunk**:
Atomic retrievable unit with `chunk_id`, `subject_id`, `source_version`, and citation offsets. Written to KB Store on `teacher_ingest`; embedding upserted to `VectorStore`; superseded versions tombstoned in both.
_Avoid_: document, page

**vector_index**:
The non-canonical embedding layer behind `VectorStore`. In v1 this is pgvector in Postgres, implemented as a swappable persistence adapter; it must not be the only copy of chunk text.
_Avoid_: second knowledge base

**vector_index_entry**:
One embedding record for a `kb_chunk`, carrying `chunk_id`, `subject_id`, `material_id`, `source_version`, and the embedding vector. It intentionally omits canonical text; KB Store remains the source of truth for the chunk body and citations.
_Avoid_: vector document as canonical material, storing chunk text only in pgvector

**kb_vector_index_rebuild**:
Application service (exposed as the `discord-bot-rebuild-kb-index` CLI) that recreates one subject's `vector_index` from canonical KB Store contents: list materials, chunk, embed, and atomically replace that subject's entries. A failed rebuild leaves the existing index untouched; other subjects are never affected.
_Avoid_: manual vector SQL fixes, vector index as source of truth, cross-subject rebuilds

**text_embedding_client**:
Port that creates embeddings for KB chunk text and A2 query text without exposing provider SDKs to application code. Implementations use model aliases such as `LITELLM_EMBEDDING_MODEL`; application code passes logical caller metadata, not provider-specific model IDs. Production adapter is `OpenAIEmbeddings` at the LiteLLM proxy under `adapters/llm`.
_Avoid_: direct embedding SDK call in A6/A2, hard-coded embedding model, `import litellm`

**a2_query_embedding**:
Embedding of the student's current pedagogical question used only to search `VectorStore` for same-subject KB chunks. It is operational retrieval data, not memory, feedback, or a source of course truth.
_Avoid_: storing query embeddings as student memory, using query embedding as citation source

**vector_search_hit**:
Ranked `VectorStore` search result that points back to canonical KB data with `chunk_id`, `material_id`, `source_version`, `subject_id`, and score. A2 must hydrate text/citations from KB Store before answering.
_Avoid_: answer source, generated citation, cross-subject hit

**Config Store**:
Official course dates, rules, modality, active evaluables. Written only by A6 config pipeline; read by A3, A4, `OutputPolicy`. Exposed via per-field reads keyed by `config_store_field`.
_Avoid_: settings, admin config

**config_store_field**:
One published Config Store category: `dates`, `rules`, `modality`, or `active_evaluables`. Each field is read independently with its own value and `source_version`.
_Avoid_: config key, setting name, config_field

**active_evaluable**:
A member of the published Config Store `active_evaluables` list: a `label` plus `assistance_mode_floor` for `OutputPolicy` and for A2 consigna-anchored KB preload (`source_label` match). Draft proposals build the published complete list via activate/deactivate operations; the store still publishes the resulting list wholesale.
_Avoid_: assignment, homework item

**source_version**:
Opaque identifier for the published revision of one `config_store_field` in one `subject_id`. Returned on every available read; assigned on write.
_Avoid_: updated_at, row id

**config_store_version_history**:
Audit history of confirmed Config Store field publications, preserving obsolete values after the current value is replaced. A3 and `OutputPolicy` read the current published field; the write path still records each confirmed `source_version`.
_Avoid_: overwrite-only config, change log as truth source

**config_update_draft**:
Pending A6 proposal extracted from `/actualizar-catedra` input and held by the paused A6 confirmation graph, including candidate `config_store_field` values, source fragments, and per-field status. A field is confirmable only when it has a clear source fragment; the draft is not published Config Store truth until an authorized teacher or assistant confirms one or more fields from it. See [ADR-0004 §1](docs/adr/0004-langgraph-and-tool-calling.md#1-langgraph-owns-orchestration-persistence-tools-and-via-langsmith-tracing).
_Avoid_: extracted config, pending write, auto-update

**a6_draft_index**:
Minimal locator for paused `config_update_draft` threads used by `retention_sweep`; it is not the draft or Config Store truth. See [ADR-0004 §1](docs/adr/0004-langgraph-and-tool-calling.md#1-langgraph-owns-orchestration-persistence-tools-and-via-langsmith-tracing).
_Avoid_: Config Update Draft Store, draft rows in Config Store, reading checkpoint internals during retention

**config_update_extraction**:
Hybrid A6 interpretation step that proposes typed Config operations through the forced `propose_config_operations` schema, applies deterministic merge/list resolution against published Config, then validates every `source_fragment` as a verbatim substring (exact match; recovery of LLM spans abbreviated with `...` / `…`; or recovery when real cronograma lines were stitched without the intervening rows — anchors must appear in order in the source). Invalid, unsupported, unavailable, or no-confirmable-field extraction produces no draft, no publishable Config Store truth, and must not bypass teacher confirmation.
_Avoid_: free-form parsing, automatic config write, guessed course truth, blind full-field replace without an explicit replace signal

**config_update_confirmation**:
Authorized teacher or assistant decision, revalidated for the same `subject_id` and registered teacher material surface, that resumes the A6 confirmation graph and publishes selected fields from a `config_update_draft` into Config Store. Confirmation is field-by-field via Discord buttons on the ephemeral preview (`/confirmar-catedra` is not registered); each confirmed `config_store_field` receives its own `source_version`, replaces the prior published value for that field (after domain merge for dates/rules), cannot be confirmed again from the same draft, and leaves other pending fields available until the draft completes or expires.
_Avoid_: approve document, publish draft, slash-only confirmation

**config_update_confirmation_request**:
Normalized `teacher_ingest_request` variant that names a `config_update_draft` and the selected `config_store_field` values to confirm. Discord presents it as ephemeral message buttons (`custom_id` carries draft/field identity).
_Avoid_: Discord button payload as domain type, approve all command as the only path

**config_update_conflict**:
A `config_update_draft` field whose proposed value differs from the currently published Config Store value for the same `subject_id` and `config_store_field`. The teacher-facing review must show current versus proposed values with source information; no automatic merge or overwrite happens without `config_update_confirmation`.
_Avoid_: silent overwrite, auto-merge, stale config

**config_preview_embed**:
Ephemeral Discord embed for `/actualizar-catedra` built from `ConfigUpdateDraftCreated.proposals` (one field per touched `config_store_field`, current → proposed). Plain-text `body` remains the embed description / fallback. Stale confirmation outcomes add a "Revisión requerida" warning field.
_Avoid_: parsing preview from prose, public channel publish of unconfirmed values, inventing a third set of field labels

**stale_config_update_confirmation**:
Confirmation attempt for a `config_update_draft` field after the published Config Store value has changed from the value shown when the draft was created. The field must not publish; the teacher should regenerate or re-review against the current value.
_Avoid_: last write wins, stale draft overwrite

**config_store_field_unavailable**:
Read result when no row exists for the requested `(subject_id, config_store_field)`. Distinct from an available empty value (e.g. zero active evaluables).
_Avoid_: not found, missing config

**personal_admin_case**:
An administrative question about one student's individual eligibility, exception, certificate, enrollment, or procedure status. In A3 code and tests, this is distinct from a general published administrative question.
_Avoid_: eligibility check, exception decision, certificate validation

**human_referral**:
The fixed Spanish line A3 appends when it cannot answer an administrative question safely (`A3_HUMAN_REFERRAL` in `graph/agents/a3_admin/prompts.py`).
_Avoid_: teacher channel lookup, escalation target, support queue, env override

**admin_config_read_loop**:
A3's bounded native-tool loop: the first model turn must call `get_config_field(field)` or `defer_admin(reason)`; later turns use automatic tool choice, and at most four Config Store reads execute. The model chooses fields only. Values, unavailable fields, `source_version`, and provenance are rendered deterministically from Config Store results.
_Avoid_: LLM admin answer, generated course policy, unbounded reads, subject_id as a model argument

**unknown_admin_request**:
An administrative-looking request that A3 explicitly defers as `unknown`, or for which no valid Config Store read executes. A3 answers with unavailable information plus `human_referral`; it does not hand off silently.
_Avoid_: out_of_scope, unsupported topic, LLM failure as silence

**admin_reply_citation**:
A3's final v1 citation format inside the publishable reply body, naming Config Store, the `config_store_field`, and `source_version`. It is not a separate `SpecialistReply` field in this slice.
_Avoid_: uncited admin answer, structured Citation field, dispatcher-owned citation rendering

**Crisis case**:
A restricted audited record keyed by `user_id + subject_id`, separate from learning memory and feedback. The active case owns the link to its teacher crisis thread and pauses pro-active follow-up while active.
_Avoid_: incident, safety ticket

**crisis_thread_ref**:
Opaque Discord thread identifier stored on the active `Crisis case` after crisis escalation creates the teacher-facing thread. Discord adapters use it to update the existing thread, but do not decide which crisis case is active.
_Avoid_: thread ownership in adapter, duplicate prevention by channel search

**teacher_crisis_thread**:
Restricted teacher-facing Discord thread under the registered `teacher_crisis` surface that receives the crisis package and subsequent case updates. The package must not be published as a standalone channel message without a thread.
_Avoid_: crisis channel post, public escalation message, loose alert

**crisis_session_transcript**:
The current student-bot session transcript included in the initial crisis package when safety escalation creates or updates a `Crisis case`. It is broader than ordinary learning memory but narrower than the student's full historical bot usage.
_Avoid_: all history by default, LTM dump, feedback transcript

**crisis_transcript_expansion_request**:
Restricted teacher request, made from an active `teacher_crisis_thread`, for additional same-subject student-bot conversation context beyond the initial `crisis_session_transcript`. In v1 it fetches the full student-bot DM history on demand from Discord for crisis purpose, must be audited as crisis-purpose access, and must not cross `subject_id`.
_Avoid_: general history browsing, cross-subject transcript lookup

**crisis_transcript_expansion_result**:
Teacher-facing response to a `crisis_transcript_expansion_request` posted back into the same `teacher_crisis_thread`. Short histories may be sent as thread messages; long histories may be attached as a text file, but the result never leaves the crisis thread.
_Avoid_: DMing teachers, public transcript post, digest inclusion

**crisis_dm_history_fetch**:
On-demand retrieval of the bot's DM channel history with the student for a crisis transcript expansion. It avoids storing all DM transcripts preemptively; deleted or unavailable Discord messages are absent from the fetched result.
_Avoid_: general DM transcript store, cross-user DM access, historical LTM reconstruction

**crisis_transcript_access_audit**:
Restricted audit record for a `crisis_transcript_expansion_request`, capturing who requested access, when, for which `Crisis case`, and the fetch/publish outcome. It does not store the full expanded transcript content.
_Avoid_: duplicated transcript archive, unaudited crisis history access

**crisis_thread_text_command**:
Teacher text command posted inside an active `teacher_crisis_thread` to request crisis-only actions. In v1, `@bot ampliar-historial-dm` requests full same-subject DM history expansion and `@bot cerrar-caso` closes the active crisis case; both remain as text fallbacks for the primary thread buttons (**Ampliar historial DM**, **Cerrar caso** with confirm). Commands are scoped to the thread's `Crisis case`, not a general Discord command surface, and do not fetch or publish public-channel interactions.
_Avoid_: global slash command, public history command, out-of-thread transcript request, historial command outside crisis thread

**crisis_thread_action_buttons**:
Persistent Discord buttons on the initial teacher crisis package message that trigger the same restricted actions as `crisis_thread_text_command`. **Cerrar caso** requires an ephemeral confirm step before invoking close. Button `custom_id`s encode `case_id` and are handled via the component interaction router (not channel publishes).
_Avoid_: OutboundDispatcher components for crisis, removing text-command fallback, confirm-less close

**crisis_case_closure_audit**:
Restricted audit metadata recorded when a teacher or assistant closes an active `Crisis case` from its `teacher_crisis_thread`: case id, requester, close time, and `safety_hold_until`. It does not store transcript content and is not learning memory, feedback, or analytics data.
_Avoid_: ordinary memory event, digest event, unaudited manual active flag change

**safety_hold_until**:
Post-crisis follow-up pause deadline keyed by `user_id + subject_id`. A4 checks it after confirming there is no active `Crisis case`; follow-up resumes only after the deadline has passed and all other A4 eligibility gates still pass.
_Avoid_: permanent opt-out, public reminder cooldown, active case replacement

**crisis_thread_creation_result**:
Result from the Discord crisis thread adapter when a teacher crisis thread is created, carrying the new `crisis_thread_ref` back to `CrisisEscalationProtocol`. The protocol persists the reference on the `Crisis case`; the adapter does not write crisis case state.
_Avoid_: adapter-owned case update, persistence inside Discord adapter

**crisis_thread_not_found**:
Restricted failure when Discord cannot find the `crisis_thread_ref` requested for an update. The adapter does not create a replacement thread automatically; any recreate-and-relink decision belongs to `CrisisEscalationProtocol`.
_Avoid_: silent thread recreation, update fallback create

**crisis_resources**:
Student-facing support contacts in crisis replies. Faculty-wide defaults with per-subject overrides in `subject_registry`; not edited via A6 Config pipeline.
_Avoid_: crisis in Config Store, teacher-managed hotlines

## Models and env

**LiteLLM model alias**:
Model names come from `LITELLM_MODEL_DEFAULT` and `LITELLM_MODEL_REVIEW` env vars — never hard-coded provider strings in agent logic.
_Avoid_: gpt-4, claude-3 (as literals in application code)

**LITELLM_EMBEDDING_MODEL**:
Env alias for the embedding model used on `kb_chunk` ingest and A2 query embedding. Separate from chat model aliases.
_Avoid_: hard-coded embedding model IDs in application code

## Persistence

**persistence_migrations**:
Alembic revisions under `adapters/persistence/alembic/versions/`. Apply with `uv run discord-bot-migrate` (reads `DATABASE_URL`) or `upgrade_to_head(database_url)` from `adapters/persistence/migrations.py`. Integration tests call the same helper via `tests/helpers/config_store_seed.py`.
_Avoid_: repo-root alembic.ini, migrations in domain/application

**DATABASE_URL**:
SQLAlchemy connection string for Postgres (`postgresql+psycopg://…`). Required for `discord-bot-migrate` and persistence integration tests against a real database; throwaway SQLite URLs are fine in isolated tests.
_Avoid_: hard-coded DSNs in adapter code
