"""Application entry point."""

from __future__ import annotations

import sys


def main() -> None:
    """Minimal Phase 1 entry point — proves package layout without live Discord."""
    print("discord-bot skeleton ready (Phase 1)")
    print("Package layout: domain / application / adapters / infrastructure")


def run() -> int:
    """Run the entry point and return an exit code."""
    main()
    return 0


if __name__ == "__main__":
    sys.exit(run())
