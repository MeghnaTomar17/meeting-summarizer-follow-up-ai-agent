"""Field types for strict wire contracts that also arrive as parsed JSON.

Strict Pydantic models reject ``"0f..."`` strings for ``UUID`` fields in Python
validation mode. FastAPI validates request bodies in Python mode after
``json.loads``, so a strict model used as a request body (or nested in one)
rejects every well-formed JSON UUID with HTTP 422. These annotated types keep
the contracts strict, accepting only ``UUID`` instances or canonical
lower-case UUID strings, while working identically in JSON and Python mode.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from pydantic import BeforeValidator


def parse_canonical_uuid(value: object) -> UUID:
    """Accept UUID instances and canonical UUID strings only."""
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            parsed = UUID(value)
        except (TypeError, ValueError):
            raise ValueError("Value must be a canonical UUID.") from None
        if str(parsed) == value:
            return parsed
    raise ValueError("Value must be a canonical UUID.")


CanonicalUUID = Annotated[UUID, BeforeValidator(parse_canonical_uuid)]

__all__ = ["CanonicalUUID", "parse_canonical_uuid"]
