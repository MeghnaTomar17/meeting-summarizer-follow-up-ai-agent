"""Validation helpers for explicitly configured IANA timezone names."""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def validate_timezone_name(value: str | None) -> str | None:
    """Return a known IANA timezone name, preserving ``None`` when unset."""
    if value is None:
        return None
    if not value or value != value.strip():
        raise ValueError("timezone_name must be a valid IANA timezone.")
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("timezone_name must be a valid IANA timezone.") from None
    return value


__all__ = ["validate_timezone_name"]
