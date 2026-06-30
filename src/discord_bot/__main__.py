"""Allow `python -m discord_bot` execution."""

import sys

from discord_bot.main import run

if __name__ == "__main__":
    sys.exit(run())
