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


# Words that may sit between a person's name and their address without changing whose it is
# ("Priya: my email is priya@..."). Anything else in between ("Rahul, please send it to ...")
# means the name merely occurs near the address.
_LINK_WORDS = frozenset({
    "email", "e-mail", "mail", "address", "id", "is", "at", "my", "reach", "me", "contact",
    "on", "use", "can", "be", "reached", "s", "mine", "work", "personal", "official", "the", "this",
})
_MAX_LINK_CHARS = 48


def _name_tokens(name: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]{2,}", name.lower().replace("’", "'"))]


def _associated(name: str, email: str, source_text: str) -> bool:
    """Whether the transcript itself ties this name to this address.

    Proximity alone is not identity: "Priya: my email is priya@x.com. Rahul will prepare the
    report" must not let Rahul inherit Priya's address. A pair is accepted only when

    * the address's local part contains a distinct part of the name (priya@ for Priya Mehta), or
    * the name directly introduces the address, separated only by link words and punctuation
      ("Priya: my email is ...", "Priya's address: ...", "Priya (priya@...)"), within one sentence.

    Otherwise the address is dropped and only the name is kept for the owner to resolve.
    """
    tokens = _name_tokens(name)
    if not tokens:
        return False
    local = re.sub(r"[^a-z0-9]", "", email.split("@", 1)[0])
    if any(len(token) >= 3 and token in local for token in tokens):
        return True
    lowered = source_text.lower().replace("’", "'")
    pattern = rf"(?<![\w.+-]){re.escape(email)}(?![\w-]|\.\w)"
    for found in re.finditer(pattern, lowered):
        before = lowered[max(0, found.start() - 80): found.start()]
        for token in tokens:
            for mention in re.finditer(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", before):
                between = before[mention.end():]
                if len(between) > _MAX_LINK_CHARS or re.search(r"[.!?\n]", between):
                    continue
                words = re.findall(r"[a-z0-9'-]+", between)
                if all(word.strip("'-") in _LINK_WORDS for word in words):
                    return True
        after = lowered[found.end(): found.end() + 24]
        for token in tokens:
            if re.match(rf"^[\s(\[,\-–:]{{1,4}}{re.escape(token)}(?![a-z0-9])", after):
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
