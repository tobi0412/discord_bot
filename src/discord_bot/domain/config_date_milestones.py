"""Pure parsing and horizon matching for published Config Store date lines."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_NAMED_LINE = re.compile(r"^\s*(?P<label>[^:=\n]+?)\s*[:=]\s*(?P<value>.+?)\s*$")

_MONTH_ALIASES: dict[str, int] = {
    "ene": 1,
    "enero": 1,
    "feb": 2,
    "febrero": 2,
    "mar": 3,
    "marzo": 3,
    "abr": 4,
    "abril": 4,
    "may": 5,
    "mayo": 5,
    "jun": 6,
    "junio": 6,
    "jul": 7,
    "julio": 7,
    "ago": 8,
    "agosto": 8,
    "set": 9,
    "sep": 9,
    "sept": 9,
    "septiembre": 9,
    "oct": 10,
    "octubre": 10,
    "nov": 11,
    "noviembre": 11,
    "dic": 12,
    "diciembre": 12,
}

_NUMERIC_DATE = re.compile(r"^(?P<day>\d{1,2})[/-](?P<month>\d{1,2})(?:[/-](?P<year>\d{2,4}))?$")
_ALPHA_DATE = re.compile(
    r"^(?P<day>\d{1,2})[-\s./]*(?P<month>[A-Za-záéíóúñÁÉÍÓÚÑ]+)"
    r"(?:[-\s./]*(?P<year>\d{2,4}))?$"
)
_DE_DATE = re.compile(
    r"^(?P<day>\d{1,2})\s+de\s+(?P<month>[A-Za-záéíóúñÁÉÍÓÚÑ]+)"
    r"(?:\s+de\s+(?P<year>\d{2,4}))?$",
    re.IGNORECASE,
)

REMINDER_HORIZONS_DAYS: tuple[int, ...] = (30, 7, 1)


@dataclass(frozen=True, slots=True)
class ConfigDateMilestone:
    """One named milestone line with a resolved calendar date."""

    label: str
    event_date: date
    source_line: str


def parse_config_date_milestones(
    dates_text: str, *, today: date
) -> tuple[ConfigDateMilestone, ...]:
    """Parse ``Name: date`` lines; skip unparseable or non-milestone text."""
    milestones: list[ConfigDateMilestone] = []
    for raw_line in dates_text.splitlines():
        match = _NAMED_LINE.match(raw_line)
        if match is None:
            continue
        label = " ".join(match.group("label").split())
        value = match.group("value").strip()
        if not label or not value:
            continue
        event_date = parse_milestone_date(value, today=today)
        if event_date is None:
            continue
        milestones.append(
            ConfigDateMilestone(label=label, event_date=event_date, source_line=raw_line.strip())
        )
    return tuple(milestones)


def parse_milestone_date(value: str, *, today: date) -> date | None:
    """Resolve a single-date token; fail closed on ranges or unknown shapes."""
    token = value.strip()
    if not token or " al " in token.casefold() or "–" in token or "—" in token:
        return None
    # Prefer the first parenthetical / trailing date-like token when present.
    if "(" in token and ")" in token:
        inner = token[token.index("(") + 1 : token.index(")")]
        parsed_inner = _parse_date_token(inner.strip(), today=today)
        if parsed_inner is not None:
            return parsed_inner
    return _parse_date_token(token, today=today)


def matching_reminder_horizons(
    *,
    event_date: date,
    today: date,
    horizons: tuple[int, ...] = REMINDER_HORIZONS_DAYS,
) -> tuple[int, ...]:
    """Return the active horizon band for ``today`` (catch-up friendly).

    Horizons are treated as half-open bands between consecutive thresholds so a
    missed exact day still fires once (dedup prevents repeats)::

        days_left in (next_horizon, horizon]  →  that horizon
        e.g. 30-day band: 8..30 days left; 7-day: 2..7; 1-day: 1.
    """
    days_left = (event_date - today).days
    if days_left <= 0:
        return ()
    ordered = tuple(sorted(horizons, reverse=True))
    matched: list[int] = []
    for index, horizon in enumerate(ordered):
        lower = ordered[index + 1] if index + 1 < len(ordered) else 0
        if lower < days_left <= horizon:
            matched.append(horizon)
    return tuple(matched)


def _parse_date_token(token: str, *, today: date) -> date | None:
    cleaned = token.strip().rstrip(".")
    for pattern in (_NUMERIC_DATE, _DE_DATE, _ALPHA_DATE):
        match = pattern.match(cleaned)
        if match is None:
            continue
        day = int(match.group("day"))
        month_raw = match.group("month")
        year_raw = match.group("year")
        month = _resolve_month(month_raw)
        if month is None:
            continue
        year = _resolve_year(year_raw, today=today, month=month, day=day)
        try:
            return date(year, month, day)
        except ValueError:
            return None
    return None


def _resolve_month(raw: str) -> int | None:
    if raw.isdigit():
        month = int(raw)
        return month if 1 <= month <= 12 else None
    return _MONTH_ALIASES.get(raw.casefold())


def _resolve_year(raw: str | None, *, today: date, month: int, day: int) -> int:
    if raw is None:
        candidate = date(today.year, month, day)
        if candidate < today - timedelta(days=180):
            return today.year + 1
        return today.year
    year = int(raw)
    if year < 100:
        year += 2000
    return year


def reminder_dedup_key(
    *,
    user_id: str,
    label: str,
    horizon_days: int,
    event_date: date,
) -> str:
    """Stable Store key for one reminder send."""
    slug = re.sub(r"\s+", "-", label.casefold().strip())
    slug = re.sub(r"[^a-z0-9áéíóúñ\-]+", "", slug)
    return f"{user_id}:{slug}:{horizon_days}d:{event_date.isoformat()}"


def local_today(now: datetime, *, timezone_name: str | None = None) -> date:
    """Calendar day in the course timezone when provided; else the clock's date."""
    if timezone_name:
        try:
            zone = ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError:
            return now.date()
        aware = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
        return aware.astimezone(zone).date()
    return now.date()
