"""Normalization shared by every writer of meeting participant names and emails."""

from __future__ import annotations

from email_validator import EmailNotValidError, validate_email

MAX_NAME_LENGTH = 200
MAX_PARTICIPANTS_PER_MEETING = 100
MAX_EMAIL_LENGTH = 254


def normalize_display_name(value: str) -> str:
    """Trim a name and reject blank, over-long or control-character input."""
    if not isinstance(value, str):
        raise ValueError("Participant name must be text.")
    name = value.strip()
    if not name:
        raise ValueError("Participant name is required.")
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"Participant name must be at most {MAX_NAME_LENGTH} characters.")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError("Participant name must not contain control characters.")
    return name


def name_key(value: str) -> str:
    """Identity key used to prevent silent duplicates within one meeting."""
    return value.strip().lower()


def normalize_participant_names(values: list[str]) -> list[str]:
    """Trim names, drop blanks and case-insensitive repeats, keep entry order."""
    seen: set[str] = set()
    names: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            continue
        name = normalize_display_name(value)
        key = name_key(name)
        if key not in seen:
            seen.add(key)
            names.append(name)
    if len(names) > MAX_PARTICIPANTS_PER_MEETING:
        raise ValueError(
            f"A meeting can list at most {MAX_PARTICIPANTS_PER_MEETING} participants."
        )
    return names


def normalize_email(value: str) -> str:
    """Return a lower-cased, syntactically valid address. Never infers one."""
    if not isinstance(value, str):
        raise ValueError("Email must be text.")
    candidate = value.strip()
    if not candidate or len(candidate) > MAX_EMAIL_LENGTH:
        raise ValueError("Enter a valid email address.")
    try:
        checked = validate_email(candidate, check_deliverability=False)
    except EmailNotValidError:
        raise ValueError("Enter a valid email address.") from None
    normalized = checked.normalized.lower()
    if any(char.isspace() for char in normalized):
        raise ValueError("Enter a valid email address.")
    return normalized


__all__ = [
    "MAX_EMAIL_LENGTH",
    "MAX_NAME_LENGTH",
    "MAX_PARTICIPANTS_PER_MEETING",
    "name_key",
    "normalize_display_name",
    "normalize_email",
    "normalize_participant_names",
]
