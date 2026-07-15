"""Enforce that graph/ never constructs the concrete Postgres checkpointer/store.

ADR-0004 §3 puts concrete `PostgresSaver`/`PostgresStore` construction in `main/`,
not `graph/`. import-linter can't express this — it forbids an external *subpackage*
(`langgraph.checkpoint.postgres` / `langgraph.store.postgres`), which import-linter
rejects — so the rule is checked here instead.
"""

from __future__ import annotations

import re
from pathlib import Path

_GRAPH_DIR = Path(__file__).resolve().parents[2] / "src" / "discord_bot" / "graph"
_REPO_ROOT = Path(__file__).resolve().parents[2]
_FORBIDDEN = re.compile(
    # `import langgraph.checkpoint.postgres[.aio]` / `from langgraph.checkpoint.postgres import …`
    r"\blanggraph\.(?:checkpoint|store)\.postgres\b"
    # `from langgraph.checkpoint import postgres` (submodule via parent)
    r"|\bfrom\s+langgraph\.(?:checkpoint|store)\s+import\b[^\n]*\bpostgres\b"
)


def test_graph_never_imports_concrete_postgres_persistence() -> None:
    offenders = sorted(
        str(path.relative_to(_REPO_ROOT))
        for path in _GRAPH_DIR.rglob("*.py")
        if _FORBIDDEN.search(path.read_text(encoding="utf-8"))
    )
    assert offenders == [], (
        "graph/ must not construct the concrete Postgres checkpointer/store; "
        f"build it in main/ (ADR-0004 §3). Offending files: {offenders}"
    )
