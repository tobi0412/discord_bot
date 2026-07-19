"""Pure session-reuse decision — the 30-minute inactivity boundary (ADR-0004 §1).

STM lives on the checkpointer keyed by a per-session ``thread_id``; the
``last_turn_at`` needed to decide reuse-vs-close would live *inside* the very
checkpoint we are trying to select, so it is mirrored out-of-band on the Store
session pointer and fed to this pure resolver *before* the graph runs. The same
boundary drives the pre-turn wrapper and the retention sweep (#131).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from discord_bot.domain.models import OriginVisibility
from discord_bot.domain.turn import StmSnapshot

DEFAULT_SESSION_INACTIVITY_TIMEOUT = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class SessionPointer:
    """Out-of-band session fields needed before selecting a checkpoint thread."""

    session_token: str
    last_turn_at: datetime
    active_intent: str | None
    origin_visibility: OriginVisibility


def reconcile_session_pointer(
    *,
    pointer: SessionPointer | None,
    checkpoint_stm: StmSnapshot | None,
) -> SessionPointer | None:
    """Prefer checkpointed state when persistence outpaced the session pointer."""
    if pointer is None or checkpoint_stm is None:
        return pointer
    topic_visibility = (
        checkpoint_stm.active_intent_origin_visibility
        or checkpoint_stm.origin_visibility
        or OriginVisibility.DM
    )
    return SessionPointer(
        session_token=pointer.session_token,
        last_turn_at=checkpoint_stm.last_turn_at or pointer.last_turn_at,
        active_intent=checkpoint_stm.active_intent,
        origin_visibility=topic_visibility,
    )


@dataclass(frozen=True, slots=True)
class SessionReuse:
    """The prior session is still active; reuse its checkpoint thread."""

    session_token: str


@dataclass(frozen=True, slots=True)
class SessionOpen:
    """No active session; open a fresh one (closing the prior, if any)."""


SessionDecision = SessionReuse | SessionOpen


def resolve_session(
    *,
    session_token: str | None,
    last_turn_at: datetime | None,
    now: datetime,
    timeout: timedelta = DEFAULT_SESSION_INACTIVITY_TIMEOUT,
) -> SessionDecision:
    """Reuse the session when it exists and is within the inactivity window.

    Closes (``SessionOpen``) when there is no pointer, no recorded activity, or
    the gap has reached ``timeout`` — matching the retired ``InProcessMemoryStore``
    boundary (``elapsed >= timeout`` closes; ``elapsed < timeout`` reuses).
    """
    if session_token is None or last_turn_at is None:
        return SessionOpen()
    if now - last_turn_at < timeout:
        return SessionReuse(session_token=session_token)
    return SessionOpen()
