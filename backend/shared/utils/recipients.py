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
    return re.findall(r"[a-z0-9]+", name.lower())


def _associated(name: str, email: str, source_text: str) -> bool:
    """Whether the transcript itself ties this name to this address.

    Proximity alone is not identity: "Priya: my email is priya@x.com. Rahul will prepare the
    report" must not let Rahul inherit Priya's address. A pair is accepted only when

    * the address's local part matches the full supplied name, or starts with an exact
      single supplied first-name component (not a substring or surname suffix), or
    * the name directly introduces the address, separated only by link words and punctuation
      ("Priya: my email is ...", "Priya's address: ...", "Priya (priya@...)"), within one sentence.

    Otherwise the address is dropped and only the name is kept for the owner to resolve.
    """
    tokens = _name_tokens(name)
    local_tokens = _name_tokens(email.split("@", 1)[0].split("+", 1)[0])
    if name.isascii() and tokens:
        if len(tokens) == 1:
            if len(tokens[0]) >= 3 and local_tokens[:1] == tokens:
                return True
        elif local_tokens == tokens or local_tokens == ["".join(tokens)]:
            return True
    lowered = source_text.lower().replace("’", "'")
    # Match the whole supplied name in direct introductions too. Testing each
    # token separately would still let a shared surname establish a wrong pair.
    normalized_name = name.lower().replace("’", "'")
    name_pattern = rf"(?<!\w){re.escape(normalized_name)}(?!\w)"
    pattern = rf"(?<![\w.+-]){re.escape(email)}(?![\w-]|\.\w)"
    for found in re.finditer(pattern, lowered):
        start = max(0, found.start() - len(name) - _MAX_LINK_CHARS)
        before = lowered[start: found.start()]
        for mention in re.finditer(name_pattern, before):
            # A suffix of a longer introduction ("Gupta" in "Rohan Gupta's
            # address") is not the complete person named by that introduction.
            position = start + mention.start()
            preceding = re.search(r"([\w'-]+)[ \t]+$", lowered[max(0, position - 80):position])
            if preceding and preceding.group(1) not in _LINK_WORDS | {"for", "to", "ask", "from"}:
                continue
            between = before[mention.end():]
            if len(between) > _MAX_LINK_CHARS or re.search(r"[.!?\n]", between):
                continue
            words = re.findall(r"[a-z0-9'-]+", between)
            if all(word.strip("'-") in _LINK_WORDS for word in words):
                return True
        after = lowered[found.end():]
        if re.match(rf"^[\s(\[,\-–:]{{1,4}}{name_pattern}(?=\s*(?:$|[)\].,;:!?]))", after):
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
    candidates: list[tuple[str | None, str | None]] = []
    named_claims: dict[str, set[str]] = {}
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
        candidates.append((name, email))
        if source_text is not None and name is not None and email is not None:
            named_claims.setdefault(email, set()).add(name.casefold())

    for name, email in candidates:
        # If multiple distinct named suggestions independently match one address,
        # don't let input order decide whom the shared address belongs to.
        if name is not None and email is not None and len(named_claims.get(email, ())) > 1:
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
