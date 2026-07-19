"""Domain entities, value objects, and ports (interfaces).

Import concrete names from their submodules (``discord_bot.domain.models`` for
shared identifiers/enums; ``discord_bot.domain.{crisis,kb,config_update,feedback,
subject,turn}`` for context types; ``discord_bot.domain.ports.*`` for ports) —
this package intentionally exposes no re-export surface.
"""
