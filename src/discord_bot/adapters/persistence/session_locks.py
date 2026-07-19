"""One asyncio.Lock per shared SQLAlchemy Session.

A SQLAlchemy ``Session`` is not safe for concurrent use, but the composition root
shares a single ``Session`` across many store instances. Each store runs its sync
work in ``asyncio.to_thread``, so without serialization two stores (or the scheduler
and a message handler) could interleave thread-pool work on the same ``Session``.

Keying the lock by the ``Session`` object — rather than by store instance — makes
every store that shares a ``Session`` serialize against the *same* lock, so those
concurrent ``to_thread`` calls cannot overlap. Stores given their own ``Session``
(e.g. in unit tests) get their own lock, so isolation is preserved.
"""

from __future__ import annotations

import asyncio
from weakref import WeakKeyDictionary

from sqlalchemy.orm import Session

_SESSION_LOCKS: WeakKeyDictionary[Session, asyncio.Lock] = WeakKeyDictionary()


def session_lock(session: Session) -> asyncio.Lock:
    """Return the shared lock guarding ``session`` across every store that holds it."""
    lock = _SESSION_LOCKS.get(session)
    if lock is None:
        lock = asyncio.Lock()
        _SESSION_LOCKS[session] = lock
    return lock
