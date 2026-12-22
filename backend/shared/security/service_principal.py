"""Short-lived service identity assertions for narrowly scoped internal APIs."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import jwt
from jwt.exceptions import PyJWTError as JWTError
from shared.security.rsa_keys import signing_key, verification_key

SERVICE_PRINCIPAL_TYPE = "service_principal"
OUTBOX_PUBLICATION_ISSUER = "meeting-service"
OUTBOX_PUBLICATION_AUDIENCE = "ai-service:outbox-publication"
MAX_SERVICE_PRINCIPAL_TTL_SECONDS = 60


def create_service_principal(
    service_name: str,
    *,
    private_key: str,
    issuer: str,
    audience: str,
    expires_seconds: int,
) -> str:
    """Create a short-lived RS256 assertion identifying a service caller."""
    if not service_name or expires_seconds <= 0:
        raise ValueError("Service identity and a positive lifetime are required.")
    issued_at = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": service_name,
            "type": SERVICE_PRINCIPAL_TYPE,
            "iss": issuer,
            "aud": audience,
            "iat": issued_at,
            "exp": issued_at + timedelta(seconds=expires_seconds),
        },
        signing_key(private_key),
        algorithm="RS256",
    )


def verify_service_principal(
    token: str,
    *,
    public_key: str,
    issuer: str,
    audience: str,
    subject: str,
) -> str:
    """Verify a service identity assertion for one issuer, subject and audience."""
    claims = jwt.decode(
        token,
        verification_key(public_key),
        algorithms=["RS256"],
        issuer=issuer,
        audience=audience,
        options={"require": ["exp", "iat"]},
    )
    issued_at = claims.get("iat")
    expires_at = claims.get("exp")
    if (
        isinstance(issued_at, bool)
        or not isinstance(issued_at, (int, float))
        or (isinstance(issued_at, float) and not math.isfinite(issued_at))
        or isinstance(expires_at, bool)
        or not isinstance(expires_at, (int, float))
        or (isinstance(expires_at, float) and not math.isfinite(expires_at))
    ):
        raise JWTError("Invalid service principal lifetime.")
    lifetime = expires_at - issued_at
    if not 0 < lifetime <= MAX_SERVICE_PRINCIPAL_TTL_SECONDS:
        raise JWTError("Invalid service principal lifetime.")
    if claims.get("type") != SERVICE_PRINCIPAL_TYPE or claims.get("sub") != subject:
        raise JWTError("Invalid service principal identity.")
    return subject


__all__ = [
    "SERVICE_PRINCIPAL_TYPE",
    "OUTBOX_PUBLICATION_ISSUER",
    "OUTBOX_PUBLICATION_AUDIENCE",
    "MAX_SERVICE_PRINCIPAL_TTL_SECONDS",
    "create_service_principal",
    "verify_service_principal",
]
