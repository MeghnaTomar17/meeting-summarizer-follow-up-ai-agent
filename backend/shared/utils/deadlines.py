"""Deterministic, timezone-aware resolution of task deadlines stated in a meeting.

The language model only *quotes* the words that state a deadline. Everything
that needs calendar arithmetic (the year, relative days, clock times, the
timezone) is decided here, from a trusted meeting reference date, so a small
local model can never invent a year.

Documented policy (see docs/engineering/deadline-resolution.md):

* A meeting reference is the meeting's own local calendar date, derived from its
  stored ``scheduled_at`` instant and IANA ``timezone_name``. It is never taken
  from the host clock or a default year.
* An explicit full date (with a year) is preserved exactly as stated.
* A year-less date ("December 23") is the next occurrence on or after the
  meeting date. If that is more than ``MAX_YEARLESS_LOOKAHEAD_DAYS`` away the
  phrase is treated as ambiguous and no deadline is produced.
* ``today``, ``tomorrow`` and a bare weekday ("Friday", "this Friday", meaning
  the next such weekday strictly after the meeting date) are resolved only with
  a reference. ``next <weekday>``, ``last ...``, ranges, numeric ``12/23`` forms
  and day-only phrases ("the 23rd") are ambiguous and yield ``None``.
* An explicit clock time ("5 PM", "17:30", "noon") is kept. Otherwise the
  deadline is *date-only* and stored as the last microsecond of that local day.
  ``is_date_only`` recognises that convention, so presentation can avoid showing
  an inferred end-of-day as if it had been stated.
* Without a reference only explicit full dates are accepted. Nothing is ever
  fabricated. A deadline that *was* resolved to a date but cannot become an instant
  (no meeting timezone, an unknown timezone, or a local time skipped by a clock
  change) is not guessed: ``DeadlineRepresentationError`` is raised so the caller
  fails the operation visibly. Text that resolves to nothing (unparseable,
  ambiguous, ungrounded) simply yields no deadline and never raises.
* Ambiguity is preferred to a wrong date: a numeric ``12/23``, a day number that
  cannot be tied to a month ("Monday the 28th"), a range or choice ("22-24",
  "22 or 23"), and an explicit year more than ``EXPLICIT_YEAR_WINDOW`` years from
  the meeting (a misread "2000") all yield no date.
* A time is kept only when unambiguous: "5 PM", "17:30", "09:30", "noon", "1930
  hours". A bare "5:00", "12 AM", or any phrase naming a zone ("5 PM EST") keeps
  the date but is stored date-only, because the instant cannot be known.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DATE_ONLY_MICROSECOND = 999_999
MAX_YEARLESS_LOOKAHEAD_DAYS = 180
# A model-proposed date that has no quoted source words must fall in this window.
MAX_UNQUOTED_LOOKAHEAD_DAYS = 366

_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9, "october": 10,
    "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
_WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))
_YEAR_RE = r"(?:19|20)\d{2}"

_MONTH_DAY = re.compile(
    rf"\b(?P<mon>{_MONTH_RE})\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b"
    rf"(?:\s*,?\s*(?P<year>{_YEAR_RE})\b)?",
    re.IGNORECASE,
)
_DAY_MONTH = re.compile(
    rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon>{_MONTH_RE})\b\.?"
    rf"(?:\s*,?\s*(?P<year>{_YEAR_RE})\b)?",
    re.IGNORECASE,
)
_ISO = re.compile(r"\b(?P<year>\d{4})-(?P<mon>\d{2})-(?P<day>\d{2})\b")
_RELATIVE = re.compile(
    r"\b(?:(?P<mod>next|last|previous|coming)\s+)?"
    r"(?P<word>today|tomorrow|" + "|".join(_WEEKDAYS) + r")\b",
    re.IGNORECASE,
)
_TIME_12H = re.compile(
    r"\b(?P<hour>\d{1,2})(?::(?P<minute>[0-5]\d))?\s*(?P<ampm>[ap])\.?m\b\.?",
    re.IGNORECASE,
)
_TIME_24H = re.compile(r"\b(?P<hour>[01]?\d|2[0-3]):(?P<minute>[0-5]\d)\b")
# "1930 hours": a military time, never a year.
_MILITARY = re.compile(r"\b(?P<hour>[01]\d|2[0-3])(?P<minute>[0-5]\d)\s*(?:hours?|hrs?|h)\b", re.IGNORECASE)
# A stated zone ("EST", "IST", "UTC", "+05:30") cannot be reconciled with the meeting zone here.
_ZONE_WORD = re.compile(
    r"\b(?:UTC|GMT|[ECMP][SD]T|IST|BST|CET|CEST|JST|AEST|AEDT|NZST|SGT|HKT|PKT|WIB)\b|(?<=\d)\s?[+-]\d{2}:?\d{2}\b"
)
# Dates the parser does not understand must make the phrase ambiguous, not be ignored.
_NUMERIC_DATE = re.compile(r"\b\d{1,2}\s*[/.]\s*\d{1,2}(?:\s*[/.]\s*\d{2,4})?\b")
_ORDINAL = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)\b", re.IGNORECASE)
# An explicit year this far from the meeting date is far more likely a misread number.
EXPLICIT_YEAR_WINDOW = 5
_NOON = re.compile(r"\bnoon\b", re.IGNORECASE)
_NON_ALNUM = re.compile(r"[^0-9a-z:]+")
# "22-24 Dec", "Dec 22 to 24", "Dec 22 or 23": the deadline is a range or a choice, not a date.
_RANGE_AFTER = re.compile(
    r"\s*(?:-|–|—|to\b|through\b|thru\b|or\b|and\b)\s*\d{1,2}(?:st|nd|rd|th)?\b(?!\s*(?::|[ap]\.?m\b))",
    re.IGNORECASE,
)
_RANGE_BEFORE = re.compile(
    r"\d{1,2}(?:st|nd|rd|th)?\s*(?:-|–|—|to|through|thru|or|and)\s*$", re.IGNORECASE
)


def _is_range(text: str, start: int, end: int) -> bool:
    return bool(_RANGE_AFTER.match(text, end)) or bool(_RANGE_BEFORE.search(text[:start]))


class DeadlineRepresentationError(ValueError):
    """A stated deadline cannot be represented as an instant in the meeting timezone."""


@dataclass(frozen=True)
class ResolvedDeadline:
    """A deadline as an aware UTC instant plus whether a clock time was stated."""

    due_at: datetime
    date_only: bool


def is_date_only(due_at: datetime) -> bool:
    """Whether ``due_at`` follows the date-only end-of-local-day convention."""
    return due_at.microsecond == DATE_ONLY_MICROSECOND


def format_deadline(due_at: datetime, timezone_name: str | None) -> str:
    """Plain-text deadline in the meeting's zone; date-only is never shown as a time."""
    try:
        zone = ZoneInfo(timezone_name) if timezone_name else timezone.utc
    except (ZoneInfoNotFoundError, ValueError):
        zone = timezone.utc
    local = due_at.astimezone(zone)
    day = f"{local.day} {local:%b %Y}"
    if is_date_only(due_at):
        return f"{day} (date only)"
    return f"{day}, {local:%H:%M} {local.tzname() or ''}".rstrip()


def normalize_for_grounding(value: str) -> str:
    """Lowercase alphanumeric words so quoted text can be matched to the source."""
    return " ".join(_NON_ALNUM.sub(" ", value.lower()).split())


def is_grounded(quote: str, source_text: str) -> bool:
    """Whether the quoted words appear, word for word, in the source text."""
    needle = normalize_for_grounding(quote)
    return bool(needle) and f" {needle} " in f" {normalize_for_grounding(source_text)} "


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _next_yearless(month: int, day: int, reference: date) -> date | None:
    for year in (reference.year, reference.year + 1):
        candidate = _safe_date(year, month, day)
        if candidate is not None and candidate >= reference:
            if (candidate - reference).days > MAX_YEARLESS_LOOKAHEAD_DAYS:
                return None
            return candidate
    return None


def _parse_time(text: str) -> time | None:
    """An unambiguous clock time in the meeting's own zone, else ``None`` (date-only)."""
    if _ZONE_WORD.search(text):
        return None  # a stated zone might differ from the meeting's: never guess the instant
    found: set[time] = set()
    covered: list[tuple[int, int]] = []
    for match in _TIME_12H.finditer(text):
        hour = int(match["hour"])
        if not 1 <= hour <= 12:
            continue
        if hour == 12 and match["ampm"].lower() == "a":
            continue  # "12 AM" can mean the start or the end of that day
        hour = hour % 12 + (12 if match["ampm"].lower() == "p" else 0)
        found.add(time(hour, int(match["minute"] or 0)))
        covered.append(match.span())
    for match in _MILITARY.finditer(text):
        found.add(time(int(match["hour"]), int(match["minute"])))
        covered.append(match.span())
    for match in _TIME_24H.finditer(text):
        if any(start <= match.start() < end for start, end in covered):
            continue
        raw_hour = match["hour"]
        # "5:00" alone is ambiguous (morning or evening); only 13-23 or "05:00" are unambiguous.
        if int(raw_hour) >= 13 or (len(raw_hour) == 2 and raw_hour.startswith("0")):
            found.add(time(int(raw_hour), int(match["minute"])))
    if _NOON.search(text):
        found.add(time(12, 0))
    # Several different clock times are ambiguous: keep the date, drop the time.
    return next(iter(found)) if len(found) == 1 else None


def parse_deadline_text(
    text: str, *, reference_date: date | None
) -> tuple[date, time | None] | None:
    """Resolve quoted deadline words to a local date and optional clock time."""
    candidates: list[tuple[int, date | None]] = []

    def add(position: int, value: date | None) -> None:
        candidates.append((position, value))

    if _NUMERIC_DATE.search(text):
        return None  # "12/23", "23.12": month/day order is unknowable here
    # A military time ("1930 hours") must not be read as a year.
    year_text = _MILITARY.sub(lambda found: " " * len(found.group()), text)  # same offsets

    spans: list[tuple[int, int]] = []

    def overlaps(span: tuple[int, int]) -> bool:
        return any(span[0] < end and start < span[1] for start, end in spans)

    for match in _ISO.finditer(text):
        spans.append(match.span())
        add(match.start(), _safe_date(int(match["year"]), int(match["mon"]), int(match["day"])))
    for pattern in (_MONTH_DAY, _DAY_MONTH):
        for match in pattern.finditer(year_text):
            if overlaps(match.span()):
                continue
            spans.append(match.span())
            month, day = _MONTHS[match["mon"].lower()], int(match["day"])
            if _is_range(text, match.start(), match.end()):
                add(match.start(), None)
            elif match["year"]:
                year = int(match["year"])
                implausible = (
                    abs(year - reference_date.year) > EXPLICIT_YEAR_WINDOW
                    if reference_date is not None
                    else not 1990 <= year <= 2100
                )
                add(match.start(), None if implausible else _safe_date(year, month, day))
            else:
                add(
                    match.start(),
                    None if reference_date is None else _next_yearless(month, day, reference_date),
                )
    for match in _RELATIVE.finditer(text):
        if overlaps(match.span()):
            continue
        spans.append(match.span())
        word = match["word"].lower()
        if match["mod"] is not None or reference_date is None:
            add(match.start(), None)
        elif word == "today":
            add(match.start(), reference_date)
        elif word == "tomorrow":
            add(match.start(), reference_date + timedelta(days=1))
        else:
            ahead = (_WEEKDAYS[word] - reference_date.weekday()) % 7 or 7
            add(match.start(), reference_date + timedelta(days=ahead))

    if len(candidates) != 1 or candidates[0][1] is None:
        return None
    # A day number we could not attach to a month ("Monday the 28th") makes it ambiguous.
    if any(not overlaps(m.span()) for m in _ORDINAL.finditer(year_text)):
        return None
    return candidates[0][1], _parse_time(text)


def deadline_instant(
    local_date: date, local_time: time | None, timezone_name: str
) -> ResolvedDeadline:
    """Convert a local date (and optional clock time) to an aware UTC instant."""
    try:
        zone = ZoneInfo(timezone_name)
        local = datetime.combine(
            local_date,
            (local_time or time.max).replace(tzinfo=zone, fold=1),
        )
        due_at = local.astimezone(timezone.utc)
        # Reject local times that do not exist (daylight-saving gaps, skipped days).
        if due_at.astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
            raise ValueError("Local deadline does not exist in the configured timezone.")
    except (TypeError, ValueError, OverflowError, ZoneInfoNotFoundError):
        raise DeadlineRepresentationError(
            "Task due date or meeting timezone cannot be represented."
        ) from None
    return ResolvedDeadline(due_at=due_at, date_only=local_time is None)


def _stated_dates(source_text: str, reference_date: date) -> set[date]:
    """Calendar dates the text itself writes out ("December 27", "27 Dec", "2026-12-27")."""
    found: set[date] = set()
    for pattern in (_MONTH_DAY, _DAY_MONTH, _ISO):
        for match in pattern.finditer(source_text):
            parsed = parse_deadline_text(match.group(0), reference_date=reference_date)
            if parsed is not None:
                found.add(parsed[0])
    return found


def resolve_task_deadline(
    *,
    due_text: str | None,
    model_due_date: date | None,
    reference_date: date | None,
    timezone_name: str | None,
    source_text: str | None = None,
) -> ResolvedDeadline | None:
    """Resolve one task deadline, or ``None`` when it cannot be established.

    Raises ``DeadlineRepresentationError`` when a deadline *is* stated but the
    meeting timezone is missing, unknown or skips the stated local time.

    ``due_text`` is the model's quotation of the stated deadline. When
    ``source_text`` is supplied the quotation must occur in it, so invented
    text is rejected. The model's own date, when it quoted nothing, is accepted
    only if the source text itself states that exact date (a plausible date is
    not evidence); without source text it cannot be grounded and is dropped.
    """
    if due_text is not None:
        if source_text is not None and not is_grounded(due_text, source_text):
            return None
        parsed = parse_deadline_text(due_text, reference_date=reference_date)
        if parsed is None:
            return None  # nothing resolvable was stated, so there is nothing to represent
        if timezone_name is None:
            raise DeadlineRepresentationError(
                "Task due date requires the meeting's configured timezone."
            )
        return deadline_instant(parsed[0], parsed[1], timezone_name)
    if model_due_date is None:
        return None
    if timezone_name is None:
        raise DeadlineRepresentationError(
            "Task due date requires the meeting's configured timezone."
        )
    if reference_date is None or source_text is None:
        return None
    if not 0 <= (model_due_date - reference_date).days <= MAX_UNQUOTED_LOOKAHEAD_DAYS:
        return None
    if model_due_date not in _stated_dates(source_text, reference_date):
        return None
    return deadline_instant(model_due_date, None, timezone_name)


__all__ = [
    "DATE_ONLY_MICROSECOND",
    "DeadlineRepresentationError",
    "MAX_UNQUOTED_LOOKAHEAD_DAYS",
    "MAX_YEARLESS_LOOKAHEAD_DAYS",
    "ResolvedDeadline",
    "deadline_instant",
    "format_deadline",
    "is_date_only",
    "is_grounded",
    "normalize_for_grounding",
    "parse_deadline_text",
    "resolve_task_deadline",
]
