"""Signed, short-lived authenticated-principal assertions for internal calls."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from jwt.exceptions import PyJWTError as JWTError
from shared.security.rsa_keys import signing_key, verification_key

_PRINCIPAL_TYPE = "internal_principal"
SEARCH_SERVICE_AUDIENCE = "search-service"


def create_internal_principal(
    user_id: UUID,
    *,
    private_key: str,
    algorithm: str,
    issuer: str,
    audience: str,
    expires_seconds: int,
) -> str:
    """Create a Gateway-signed assertion for one authenticated user."""
    if algorithm != "RS256":
        raise JWTError("Invalid internal principal algorithm.")
    issued_at = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "type": _PRINCIPAL_TYPE,
            "iss": issuer,
            "aud": audience,
            "iat": issued_at,
            "exp": issued_at + timedelta(seconds=expires_seconds),
        },
        signing_key(private_key),
        algorithm="RS256",
    )


def verify_internal_principal(
    token: str,
    *,
    public_key: str,
    algorithm: str,
    issuer: str,
    audience: str,
) -> UUID:
    """Verify a Gateway assertion and return only its authenticated user UUID."""
    if algorithm != "RS256":
        raise JWTError("Invalid internal principal algorithm.")
    claims = jwt.decode(
        token,
        verification_key(public_key),
        algorithms=["RS256"],
        issuer=issuer,
        audience=audience,
        options={"require": ["exp", "iat", "sub", "iss", "aud"]},
    )
    if claims.get("type") != _PRINCIPAL_TYPE:
        raise JWTError("Invalid internal principal type.")
    subject = claims.get("sub")
    if not isinstance(subject, str):
        raise JWTError("Invalid internal principal subject.")
    try:
        return UUID(subject)
    except ValueError as error:
        raise JWTError("Invalid internal principal subject.") from error
