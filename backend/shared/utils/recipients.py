"""Deterministic clean-up of model-suggested follow-up recipients.

The model only proposes who a draft might be for. Whether an address is real is
decided here, never by the model: an email is kept only when it is syntactically
valid **and** appears word for word in the transcript. Anything else is dropped
to a name-only suggestion, so one malformed recipient can no longer discard a
whole draft (or the whole follow-up operation), and no address is ever invented.
A name is never converted into an address.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from uuid import UUID

from shared.utils.participants import MAX_NAME_LENGTH, normalize_email

MAX_RECIPIENTS_PER_DRAFT = 20
_EMPTY_WORDS = frozenset({"null", "none", "n/a", "na", "nil", "unknown", "tbd", "-", "--", "?"})
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


@dataclass
class RecipientSanitization:
    """Kept recipients plus counts only (never the rejected values)."""

    recipients: list[tuple[str | None, str | None]] = field(default_factory=list)
    invalid_email: int = 0
    ungrounded_email: int = 0
    unassociated_email: int = 0
    dropped_empty: int = 0
    duplicates: int = 0
    truncated: int = 0


def clean_name(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    name = " ".join(_CONTROL.sub(" ", value).split())
    if not name or name.lower() in _EMPTY_WORDS or len(name) > MAX_NAME_LENGTH:
        return None
    try:
        UUID(name)
    except ValueError:
        return name
    return None  # an identifier is never a transcript-level name


_ASSOCIATION_WINDOW = 200


def _associated(name: str, email: str, source_text: str) -> bool:
    """Whether the name occurs near one of the address's occurrences in the transcript.

    Keeps the model from pairing a real transcript address with the wrong person.
    """
    tokens = [token for token in re.findall(r"[A-Za-z0-9'’\-]{2,}", name.lower())]
    if not tokens:
        return False
    lowered = source_text.lower()
    pattern = rf"(?<![\w.+-]){re.escape(email)}(?![\w-]|\.\w)"
    for found in re.finditer(pattern, lowered):
        window = lowered[max(0, found.start() - _ASSOCIATION_WINDOW): found.end() + _ASSOCIATION_WINDOW]
        if any(token in window for token in tokens):
            return True
    return False


def _appears_in(email: str, source_text: str) -> bool:
    # Not part of a longer address: no word/dash after it, and no ".word" continuation
    # (a trailing sentence period is fine).
    pattern = rf"(?<![\w.+-]){re.escape(email)}(?![\w-]|\.\w)"
    return re.search(pattern, source_text, re.IGNORECASE) is not None


def sanitize_suggested_recipients(
    raw: list[tuple[object, object]],
    *,
    source_text: str | None,
) -> RecipientSanitization:
    """Return valid, de-duplicated suggestions from raw ``(name, email)`` pairs.

    ``source_text`` is the transcript text. When it is ``None`` no grounding is
    requested and only syntax is checked (unit-test and legacy callers).
    """
    result = RecipientSanitization()
    seen: set[tuple[str, str]] = set()
    emails_seen: set[str] = set()
    for raw_name, raw_email in raw:
        name = clean_name(raw_name)
        email: str | None = None
        if isinstance(raw_email, str) and raw_email.strip() and raw_email.strip().lower() not in _EMPTY_WORDS:
            try:
                email = normalize_email(raw_email)
            except ValueError:
                result.invalid_email += 1
            else:
                if source_text is not None and not _appears_in(email, source_text):
                    result.ungrounded_email += 1
                    email = None
                elif source_text is not None and name is not None and not _associated(name, email, source_text):
                    result.unassociated_email += 1
                    email = None
        if name is None and email is None:
            result.dropped_empty += 1
            continue
        key = (name.lower() if name else "", email or "")
        if key in seen or (email is not None and email in emails_seen):
            result.duplicates += 1
            continue
        seen.add(key)
        if email is not None:
            emails_seen.add(email)
        if len(result.recipients) >= MAX_RECIPIENTS_PER_DRAFT:
            result.truncated += 1
            continue
        result.recipients.append((name, email))
    return result


__all__ = [
    "MAX_RECIPIENTS_PER_DRAFT",
    "RecipientSanitization",
    "clean_name",
    "sanitize_suggested_recipients",
]
