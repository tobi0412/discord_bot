"""Session/LTM/DM-binding access over the langgraph checkpointer + Store (ADR-0004 §1).

Everything here takes an *injected* ``BaseStore`` / ``BaseCheckpointSaver`` — the
concrete Postgres saver/store are constructed in ``main``. No graph node touches
these units; the session wrapper (`SessionTurnRunner`), ``SessionLifecycle``, and
the retention sweep (#131) call them around ``graph.ainvoke``.
"""
