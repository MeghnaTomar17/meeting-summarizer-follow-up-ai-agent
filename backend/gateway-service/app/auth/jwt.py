"""
Purpose: JWT encode/decode utilities.
Future responsibilities: Access/refresh tokens, claim validation.
Service ownership: gateway-service.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from jwt.exceptions import PyJWTError


def create_access_token(
    subject: str,
    *,
    secret: str,
    algorithm: str,
    expires_minutes: int,
) -> str:
    """Create a signed, expiring access token for one authenticated user."""
    if algorithm != "HS256" or not isinstance(secret, str):
        raise PyJWTError("Invalid access token signing configuration.")
    issued_at = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "type": "access",
        "iat": issued_at,
        "exp": issued_at + timedelta(minutes=expires_minutes),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_access_token(
    token: str,
    *,
    secret: str,
    algorithm: str,
) -> dict[str, object]:
    """Decode and validate a signed access token for internal verification tests."""
    if algorithm != "HS256" or not isinstance(secret, str):
        raise PyJWTError("Invalid access token verification configuration.")
    return jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp", "iat", "sub"]})
