"""Shared Discord role bits for mutually exclusive slash-command visibility."""

from __future__ import annotations

import discord

# Marker permissions for default_member_permissions (Discord Permissions V2).
# Estudiante gets pin_messages; Docente/Ayudante get manage_messages.
# pin_messages is rarely enabled on @everyone (unlike create_public_threads).
STUDENT_SLASH_COMMAND_PERMISSIONS = discord.Permissions(pin_messages=True)
STAFF_SLASH_COMMAND_PERMISSIONS = discord.Permissions(manage_messages=True)
