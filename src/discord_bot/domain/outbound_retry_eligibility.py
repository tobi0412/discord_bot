"""Pure rules for outbound send retry eligibility."""

from __future__ import annotations


def is_transient_http_status(status: int) -> bool:
    """Return whether an HTTP status from a send failure may be retried.

    429 is omitted: discord.py's HTTPClient already honors retry_after.
    """
    return status >= 500
