# Project Context

This project implements a Discord-based multi-agent assistant for university courses. Discord is the environment: guilds, channels, threads, DMs, roles, permissions, and delivery failures constrain what the system can perceive and where it can act.

The design uses one Discord bot identity and six logical agents. Agents do not publish directly; deterministic infrastructure handles routing, policy, memory, storage, safety, scheduling, and final Discord writes.

Read these files in order:

1. `architecture.md` - system boundaries, stores, Discord surfaces, and non-agent components.
2. `agents.md` - concise contracts for the six logical agents.
3. `critical-flows.md` - request lifecycle, safety, privacy, follow-up, feedback, and teacher updates.

Setup and stack choices: `adr/0000-team-sync.md`.

Optional: `task.md` is a compressed English version of the original exam statement. It should not be necessary for implementation context; the files above already encode the decisions to follow.

## Product Goal

Support students and teachers across multiple courses without replacing teachers or official channels. The bot covers theory, practice/code guidance, quizzes, published administrative info, minimal learning memory, DM follow-up, voluntary feedback digests, teacher knowledge updates, and crisis escalation.

## Non-Negotiable Invariants

- Every interaction belongs to exactly one `subject_id`.
- Course data, feedback, and crisis cases are isolated by subject.
- Student memory is isolated by `user_id + subject_id`.
- Public-channel content is public to channel readers; DM content is private.
- DM-origin content never appears in public output unless the student explicitly asks for a traced transfer of a specific fragment.
- No agent writes directly to Discord. `OutboundDispatcher` is the only writer.
- `OutputPolicy` must approve publishable output and enforce privacy and pedagogical limits.
- The bot never grades or officially corrects work.
- The bot never gives a complete evaluable solution ready to submit in a single response.
- Follow-up is DM-only, enabled by default, opt-out capable, and only sent when `dm_contactable=true`.
- Crisis handling is not tutoring, feedback, or analytics. It creates or updates a restricted crisis case and pauses pro-active follow-up.

## Glossary

- Conversation: coherent turn sequence around one intent, in one channel or thread; may continue directly with `active_specialist` without re-entering A1.
- Session: continuous usage interval for one user and one subject; closes after inactivity timeout (default 30 minutes).
- STM: volatile intra-session state, such as `active_intent`, `active_specialist`, and routing hints; cleared on session close.
- LTM: minimal cross-session learning facts used for continuity and follow-up.
- `origin_visibility`: `public` for channels/threads readable by more than student+bot, `dm` for one-to-one student-bot DM.
- `assistance_mode`: `normal`, `guided_only`, or `refuse_solution`, assigned by `OutputPolicy`.
- Crisis case: separate audited record keyed by `user_id + subject_id`, not part of ordinary memory or feedback.
