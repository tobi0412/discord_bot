"""Application entry point."""

from __future__ import annotations

import sys

from discord_bot.application.agents.a1_coordinator import A1Coordinator
from discord_bot.application.pipeline.student_turn import student_turn
from discord_bot.infrastructure.safety_classifier import HybridSafetyClassifier


def main() -> None:
    """Minimal entry point — proves package layout without live Discord."""
    print("discord-bot skeleton ready")
    print("Package layout: domain / application / adapters / infrastructure")
    print("Student turn pipeline:", student_turn.__name__)
    print("Safety classifier:", HybridSafetyClassifier.__name__)
    print("A1 coordinator:", A1Coordinator.__name__)


def run() -> int:
    """Run the entry point and return an exit code."""
    main()
    return 0


if __name__ == "__main__":
    sys.exit(run())
