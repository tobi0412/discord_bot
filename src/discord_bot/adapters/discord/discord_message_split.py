"""Split outbound text for Discord's per-message character limit."""

from __future__ import annotations

DISCORD_MESSAGE_LIMIT = 2000


def split_discord_content(content: str, *, limit: int = DISCORD_MESSAGE_LIMIT) -> tuple[str, ...]:
    """Split ``content`` into chunks that fit Discord's message size limit.

    Prefers paragraph breaks (``\\n\\n``), then line breaks, then a hard cut.
    """
    if limit <= 0:
        raise ValueError("limit must be positive")
    if not content:
        return ("",)
    if len(content) <= limit:
        return (content,)

    chunks: list[str] = []
    remaining = content
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break

        end = limit
        boundary = remaining.rfind("\n\n", 0, end)
        if boundary <= 0:
            boundary = remaining.rfind("\n", 0, end)
        if boundary <= 0:
            boundary = end

        chunk = remaining[:boundary].rstrip()
        if not chunk:
            chunk = remaining[:limit]
            boundary = limit

        chunks.append(chunk)
        remaining = remaining[boundary:].lstrip("\n")

    return tuple(chunks)
