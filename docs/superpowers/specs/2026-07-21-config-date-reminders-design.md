# Design: Config date soft reminders (#190)

**Date:** 2026-07-21  
**Issue:** [#190](https://github.com/lgonzalezrouco/discord_bot/issues/190)  
**Decision:** Approach A — sibling scheduler tick (not inside A4 LTM graph).

## Goal

Soft personal DMs when a **published** Config Store `dates` milestone is ~30 / ~7 / ~1 day away, for **every** student with `follow_up_enabled` + `dm_contactable` on that subject.

Horizons use catch-up bands (not a single calendar day): e.g. the 30-day band is `days_left ∈ (7, 30]`. Dedup still guarantees at most one DM per `(user, subject, label, horizon, event_date)`. Calendar day is taken in the subject's `course_timezone`.

## Non-goals

- Do not change A4 LTM opportunity selection, draft graph, or `followed_up_at` marking.
- Do not call `FollowUpStore.record_contact` (avoids blocking A4’s 7-day learning cooldown).
- Do not announce on public channels.
- Do not invent dates; unparsed lines are skipped (fail closed per line).

## Tick order

`retention_sweep → date_reminders (per subject) → A4 follow-up → digest`

Failures in date reminders are logged and must not stop A4/digest (same isolation pattern as sweep/follow-up).

## Components

| Piece | Layer |
|-------|--------|
| `parse_config_date_milestones` + horizon match | `domain/` pure |
| `DateReminderRunner` port | `domain/ports/` |
| `DateReminderCycle` | `graph/` |
| `FollowUpStore.list_contactable` | port + SQLAlchemy + fake |
| Dedup ledger | LangGraph `Store` namespace `("date_reminders", subject_id)` |
| Wire | `adapters/scheduler.py` + `main.py` |

## Message tone

Personal study nudge + Config Store attribution + `/seguimiento-desactivar`. Explicitly not an official announcement (A4 guardrail preserved).

## Dedup key

`(user_id, subject_id, milestone_label, horizon_days, event_date_iso)` — at most one DM per key.
