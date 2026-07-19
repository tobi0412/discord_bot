"""CLI for ops-owned subject_registry seed data."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Mapping
from datetime import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from discord_bot.adapters.persistence.session_scope import create_async_session_factory
from discord_bot.adapters.persistence.sqlalchemy_subject_registry import (
    SqlAlchemySubjectRegistry,
)
from discord_bot.adapters.persistence.subject_registration_mapping import hhmm_to_time
from discord_bot.domain.models import (
    DiscordChannelId,
    DiscordRoleId,
    GuildId,
    SubjectDisplayName,
    SubjectId,
)
from discord_bot.domain.subject import SubjectRegistration
from discord_bot.settings import DatabaseSettings

_TEXT_FIELDS = (
    "subject_id",
    "display_name",
    "guild_id",
    "student_public_channel_id",
    "teacher_material_channel_id",
    "teacher_digest_channel_id",
    "teacher_crisis_channel_id",
    "student_role_id",
    "teacher_role_id",
    "assistant_role_id",
    "course_timezone",
    "quiet_hours_start",
    "quiet_hours_end",
)
_INT_FIELDS = ("digest_day", "digest_hour")


def _required_text(payload: Mapping[str, Any], field: str) -> str:
    value = payload.get(field)
    if not isinstance(value, str) or value.strip() == "":
        msg = f"{field} must be a non-empty string"
        raise ValueError(msg)
    return value


def _required_int(payload: Mapping[str, Any], field: str) -> int:
    value = payload.get(field)
    if not isinstance(value, int):
        msg = f"{field} must be an integer"
        raise ValueError(msg)
    return value


def _validated_int_range(
    payload: Mapping[str, Any],
    field: str,
    *,
    minimum: int,
    maximum: int,
    description: str,
) -> int:
    value = _required_int(payload, field)
    if value < minimum or value > maximum:
        msg = f"{field} must be {description}"
        raise ValueError(msg)
    return value


def _validated_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError as exc:
        msg = f"course_timezone must be a valid IANA timezone: {value}"
        raise ValueError(msg) from exc
    return value


def _validated_hhmm(payload: Mapping[str, Any], field: str) -> time:
    value = _required_text(payload, field)
    if len(value) != 5 or value[2] != ":":
        msg = f"{field} must use HH:MM"
        raise ValueError(msg)
    try:
        parsed = hhmm_to_time(value)
    except (TypeError, ValueError) as exc:
        msg = f"{field} must use HH:MM"
        raise ValueError(msg) from exc
    if parsed.second != 0 or parsed.microsecond != 0:
        msg = f"{field} must use HH:MM"
        raise ValueError(msg)
    return parsed


def registration_from_mapping(payload: Mapping[str, Any]) -> SubjectRegistration:
    """Build a validated SubjectRegistration from JSON-like input."""
    return SubjectRegistration(
        subject_id=SubjectId(_required_text(payload, "subject_id")),
        display_name=SubjectDisplayName(_required_text(payload, "display_name")),
        guild_id=GuildId(_required_text(payload, "guild_id")),
        student_public_channel_id=DiscordChannelId(
            _required_text(payload, "student_public_channel_id")
        ),
        teacher_material_channel_id=DiscordChannelId(
            _required_text(payload, "teacher_material_channel_id")
        ),
        teacher_digest_channel_id=DiscordChannelId(
            _required_text(payload, "teacher_digest_channel_id")
        ),
        teacher_crisis_channel_id=DiscordChannelId(
            _required_text(payload, "teacher_crisis_channel_id")
        ),
        student_role_id=DiscordRoleId(_required_text(payload, "student_role_id")),
        teacher_role_id=DiscordRoleId(_required_text(payload, "teacher_role_id")),
        assistant_role_id=DiscordRoleId(_required_text(payload, "assistant_role_id")),
        course_timezone=_validated_timezone(_required_text(payload, "course_timezone")),
        quiet_hours_start=_validated_hhmm(payload, "quiet_hours_start"),
        quiet_hours_end=_validated_hhmm(payload, "quiet_hours_end"),
        digest_day=_validated_int_range(
            payload,
            "digest_day",
            minimum=0,
            maximum=6,
            description="between 0 and 6 using UTC Monday=0",
        ),
        digest_hour=_validated_int_range(
            payload,
            "digest_hour",
            minimum=0,
            maximum=23,
            description="between 0 and 23 UTC",
        ),
    )


def load_registration_payload(path: Path) -> dict[str, Any]:
    """Read a subject registration JSON payload from disk."""
    raw_payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_payload, dict):
        msg = "seed file must contain a JSON object"
        raise ValueError(msg)
    return raw_payload


def build_parser() -> argparse.ArgumentParser:
    """Build the seed CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Upsert one subject_registry row from JSON or flags.",
    )
    parser.add_argument("--file", type=Path, help="JSON file containing one registration")
    for field in _TEXT_FIELDS:
        parser.add_argument(f"--{field.replace('_', '-')}")
    for field in _INT_FIELDS:
        parser.add_argument(f"--{field.replace('_', '-')}", type=int)
    return parser


def registration_from_args(args: argparse.Namespace) -> SubjectRegistration:
    """Build a registration from parsed CLI args."""
    payload: dict[str, Any] = {}
    if args.file is not None:
        payload.update(load_registration_payload(args.file))
    for field in (*_TEXT_FIELDS, *_INT_FIELDS):
        value = getattr(args, field)
        if value is not None:
            payload[field] = value
    return registration_from_mapping(payload)


def database_url_from_env() -> str:
    """Return DATABASE_URL loaded from the environment or .env."""
    url = DatabaseSettings().database_url
    if url.strip() == "":
        msg = "DATABASE_URL is not set (see .env.example)"
        raise RuntimeError(msg)
    return url


async def seed_subject_registration(database_url: str, registration: SubjectRegistration) -> None:
    """Upsert one subject registration into database_url."""
    session_factory = create_async_session_factory(database_url)
    registry = SqlAlchemySubjectRegistry(session_factory)
    await registry.upsert_registration(registration)


def main() -> None:
    """Run the subject registry seed CLI."""
    parser = build_parser()
    try:
        registration = registration_from_args(parser.parse_args())
        asyncio.run(seed_subject_registration(database_url_from_env(), registration))
    except (RuntimeError, ValueError) as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc


def run() -> int:
    """Run the seed CLI and return a process exit code."""
    try:
        main()
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 1
    return 0


if __name__ == "__main__":
    sys.exit(run())
