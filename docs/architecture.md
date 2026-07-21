# Architecture

## Core Decision

Use one Discord bot and six logical agents parameterized by `subject_id`.

Do not clone agents per course. Add a course by registering a subject display name, Discord guild, surface channels, roles, and isolated store partitions at onboarding. The same agent contracts run against the resolved subject context.

The implementation should stay stack- and provider-agnostic. Model calls, Discord SDK calls, persistence, scheduling, and indexing should sit behind adapters.

## Discord Model

Tenant model: one Discord guild per subject.

Surfaces:

- Welcome channel (`bienvenida`): visible to `@everyone` (view-only for unverified members); staff/bot may post onboarding text.
- Verification channel (`verificaciones`): visible to `@everyone`; new members post their university email; `Docente` / `Ayudante` manually assign `Estudiante` after roster check. Not an agent surface.
- Student public channel (`bot-estudiantes`): visible to `Estudiante` (+ staff/bot); explicit mentions or slash commands; output is public. Mentions require the student role.
- Student DM: private tutoring, code-sensitive help, quizzes, follow-up.
- Teacher material channel: authorized teachers/assistants run `/incorporar-material`, `@bot incorporar`, or `/actualizar-catedra`.
- Teacher digest channel: aggregated voluntary feedback from A5.
- Teacher crisis channel: private channel where the bot creates or updates one thread per active crisis case.

On guild provision the bot also removes Discord’s default `general` channel when present. Threads inherit parent visibility. Any channel readable by more than student+bot is `public`, even if role-restricted.

## Deterministic Infrastructure

These are not agents:

- `AuthRoleCheck`: validates role and access before agent execution.
- `SubjectRouter`: resolves `guild_id -> subject_id`; in DM without guild context, resolves from open session binding, an explicit subject-switch command, or a disambiguation prompt among subjects where the student shares the guild and holds the student role. If no eligible subject exists, the gateway may send a minimal DM routing prompt, but no agent turn or memory write runs.
- `InputExtractor`: extracts code only from the current directed message, either fenced code block or textual attachment.
- `SafetyClassifier`: assigns `crisis_level` on every inbound student message on the parallel **`safety_monitor`** branch; also used by A2/A5 as a second barrier on their sub-tasks. Does not sequentially gate **`agent_routing`** — when crisis levels require it, **`OutputPolicy`** blocks substantive specialist publishes for that turn.
- `MemoryStore`: owns STM, LTM, preferences, retention, and visibility labels.
- `OutputPolicy`: assigns `assistance_mode`, blocks over-help, and prevents privacy leaks.
- `Scheduler`: evaluates A4 opportunities 2-5 days after session close; runs soft Config date reminders (~30/7/1 day horizon bands) for opted-in DM-contactable students; runs weekly A5 digests and supports on-demand teacher digest triggers.
- `CrisisCaseStore`: stores crisis state, teacher thread references, and restricted audit data, separate from learning memory.
- `CrisisEscalationProtocol`: creates/updates private teacher crisis threads and handles audited crisis-only transcript expansion requests from those threads.
- `OutboundDispatcher`: the only component that writes to Discord and records delivery failures.

If `OutputPolicy`, `SafetyClassifier`, or `OutboundDispatcher` cannot run, fail closed: do not publish a substantive answer.

## Stores

All stores are partitioned by `subject_id` unless stated otherwise.

- KB Store: pedagogical material, versioned and cited; written by A6 content pipeline, read by A2.
- Config Store: official dates, rules, modality, active evaluables; written only by A6 config pipeline, read by A3, A4, and `OutputPolicy`.
- A6 confirmation checkpoints: the paused LangGraph checkpoint is the temporary `/actualizar-catedra` draft awaiting field-by-field teacher confirmation. A small Store index locates drafts for confirmation and expiry sweeps; neither checkpoint nor index is administrative truth for A3, A4, or `OutputPolicy`.
- Memory Store: STM, LTM, preferences; partitioned by `user_id + subject_id`.
- DM Disambiguation Store: short-lived pre-subject DM routing prompts by `user_id`; cleared once a subject is chosen or the prompt expires.
- Feedback Store: voluntary feedback and digests by subject; not inferred from quizzes or activity.
- Crisis Case Store: active/closed crisis cases by `user_id + subject_id`; restricted purpose and access.

Do not persist raw code or conversations by default. Store minimal learning facts only. Crisis packages are the exception.

## Teacher Knowledge Updates

There are two teacher ingestion paths:

- `/incorporar-material` or `@bot incorporar`: always goes to KB Store as content. If it looks administrative, A6 may suggest `/actualizar-catedra`, but must not write Config.
- `/actualizar-catedra`: classifies teacher intent into operations, merges dates/rules (or replaces modality / rebuilds the active-evaluables list), and creates a paused, checkpoint-backed Config update draft with source fragments. The teacher confirms via ephemeral Discord buttons (not `/confirmar-catedra`); confirmed fields are versioned into Config Store, while stale fields remain unpublished.

A3 and `OutputPolicy` consume administrative truth only from Config Store. A2 consumes pedagogical truth from KB Store via semantic retrieval over versioned chunks (canonical text in KB Store; vector index is a separate adapter concern).

## Memory Model

Session closes after a configurable inactivity timeout (default 30 minutes) since `last_turn_at`.

STM lasts only for the session and stores routing state such as `subject_id`, `active_intent`, `active_specialist`, `last_turn_at`, and confidence. `active_specialist` (`A2`, `A3`, or `A5`) tracks the specialist the student is continuing with; when unset, the next message is a new conversation and routes to A1.

LTM lasts for the course plus a configurable retention window unless deleted. It can store topic, open/closed doubt, quiz to revisit, stuck/progress state, follow-up preferences, `dm_contactable`, delivery failures, and `origin_visibility`.

Student controls:

- `/ayuda` (usage guide; staff additionally see the teacher commands)
- `/mi-historial`
- `/borrar-historial` (ephemeral confirm before wipe)
- `/restablecer-perfil` (ephemeral confirm before reset)
- `/seguimiento-activar`
- `/seguimiento-desactivar`
- `/cambiar-materia` (DM-only): overwrites the student's DM subject binding for later DM turns after re-validating eligibility. It does not run a student turn, does not write LTM, and does not affect in-guild routing. The command takes a `materia` string with Discord autocomplete (up to 25 prefix-filtered choices); eligibility is re-validated on bind so typed free text that is not an eligible `subject_id` is rejected.

## Privacy Model

Every memory fact has `origin_visibility`.

When responding publicly, MemoryStore must not provide DM-origin details and OutputPolicy must block any DM-origin publication. In DM, the bot may reuse same-subject private context. A public transfer of DM content requires explicit student request, a specific fragment, policy approval, and traceable publication.
