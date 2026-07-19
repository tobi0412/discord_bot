"""Structural acceptance tests for the six visible logical-agent graphs."""

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
_AGENTS_ROOT = _REPO_ROOT / "src" / "discord_bot" / "graph" / "agents"
_REQUIRED_MODULES = (
    "__init__.py",
    "graph.py",
    "nodes.py",
    "tools.py",
    "prompts.py",
    "state.py",
)
_AGENT_PACKAGES = (
    "a1_coordinator",
    "a2_tutor",
    "a3_admin",
    "a4_follow_up",
    "a5_feedback",
    "a6_curator",
)
_RETIRED_FLAT_MODULES = (
    "a1_coordinator.py",
    "a2_tutor.py",
    "a3_admin.py",
    "a5_feedback.py",
    "a6_curator.py",
)


def test_every_logical_agent_owns_the_required_package_skeleton() -> None:
    missing = [
        str(path.relative_to(_REPO_ROOT))
        for package in _AGENT_PACKAGES
        for module in _REQUIRED_MODULES
        if not (path := _AGENTS_ROOT / package / module).is_file()
    ]

    assert missing == []


def test_retired_flat_agent_modules_are_gone() -> None:
    remaining = [
        str(path.relative_to(_REPO_ROOT))
        for module in _RETIRED_FLAT_MODULES
        if (path := _AGENTS_ROOT / module).exists()
    ]

    assert remaining == []
