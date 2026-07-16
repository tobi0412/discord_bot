"""Pure visibility rule for reusing student memory across Discord surfaces."""

from discord_bot.domain.models import OriginVisibility


def memory_origin_is_visible(
    *,
    origin_visibility: OriginVisibility,
    target_visibility: OriginVisibility,
) -> bool:
    """Return whether a memory fact may be reused on the target surface."""
    return target_visibility == OriginVisibility.DM or origin_visibility == OriginVisibility.PUBLIC
