"""AI-signed, purpose-bound authority for exact transcript-vector cleanup."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from jose import jwt
from jose.exceptions import JWTError

from shared.schemas.transcript_index_cleanup_job import (
    TRANSCRIPT_CLEANUP_COLLECTION,
    TRANSCRIPT_CLEANUP_DIMENSIONS,
    TRANSCRIPT_CLEANUP_EVENT_TYPE,
    TRANSCRIPT_CLEANUP_GENERATION,
    TRANSCRIPT_CLEANUP_MODEL,
    TRANSCRIPT_CLEANUP_MODEL_DIGEST,
    TRANSCRIPT_CLEANUP_PROVIDER,
    TranscriptIndexCleanupEnvelope,
)

_AUTHORIZATION_TYPE = "transcript_index_cleanup_authorization"
_ISSUER = "ai-service"
_AUDIENCE = "mannerai-worker:transcript-index-cleanup"
_ALGORITHM = "RS256"
_MAX_TTL_SECONDS = 120


class TranscriptIndexCleanupAuthorizationError(ValueError):
    """The cleanup authorization is invalid or does not bind this exact scope."""


def issue_transcript_index_cleanup_authorization(
    envelope: TranscriptIndexCleanupEnvelope,
    owner_id: UUID,
    *,
    private_key: str,
    service_subject: str = "meeting-service",
    expires_seconds: int = _MAX_TTL_SECONDS,
) -> str:
    if (
        not isinstance(envelope, TranscriptIndexCleanupEnvelope)
        or not isinstance(owner_id, UUID)
        or service_subject != "meeting-service"
        or type(expires_seconds) is not int
        or not 1 <= expires_seconds <= _MAX_TTL_SECONDS
    ):
        raise TranscriptIndexCleanupAuthorizationError(
            "Transcript cleanup authorization could not be issued."
        )
    try:
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

        normalized = private_key.replace("\\n", "\n")
        key = load_pem_private_key(normalized.encode(), password=None)
        if not isinstance(key, RSAPrivateKey) or key.key_size < 2048:
            raise ValueError
        now = datetime.now(timezone.utc)
        claims = {
            "sub": str(owner_id),
            "service_sub": service_subject,
            "type": _AUTHORIZATION_TYPE,
            "iss": _ISSUER,
            "aud": _AUDIENCE,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=expires_seconds)).timestamp()),
            "jti": str(uuid4()),
            "event_id": str(envelope.event_id),
            "job_id": str(envelope.job_id),
            "meeting_id": str(envelope.meeting_id),
            "transcript_id": (
                str(envelope.transcript_id) if envelope.transcript_id is not None else None
            ),
            "reason": envelope.reason.value,
            "schema_version": envelope.schema_version,
            "cleanup_generation": envelope.cleanup_generation,
            "event_type": TRANSCRIPT_CLEANUP_EVENT_TYPE,
            "collection": TRANSCRIPT_CLEANUP_COLLECTION,
            "embedding_provider": TRANSCRIPT_CLEANUP_PROVIDER,
            "embedding_model": TRANSCRIPT_CLEANUP_MODEL,
            "embedding_model_digest": TRANSCRIPT_CLEANUP_MODEL_DIGEST,
            "embedding_dimensions": TRANSCRIPT_CLEANUP_DIMENSIONS,
        }
        return jwt.encode(claims, normalized, algorithm=_ALGORITHM)
    except Exception:
        raise TranscriptIndexCleanupAuthorizationError(
            "Transcript cleanup authorization could not be issued."
        ) from None


def verify_transcript_index_cleanup_authorization(
    token: str,
    envelope: TranscriptIndexCleanupEnvelope,
    *,
    public_key: str,
    max_age_seconds: int = _MAX_TTL_SECONDS,
) -> UUID:
    if (
        not isinstance(token, str)
        or not token
        or not isinstance(envelope, TranscriptIndexCleanupEnvelope)
        or type(max_age_seconds) is not int
        or not 1 <= max_age_seconds <= _MAX_TTL_SECONDS
    ):
        raise TranscriptIndexCleanupAuthorizationError(
            "Transcript cleanup authorization is invalid."
        )
    try:
        from cryptography.hazmat.primitives.serialization import load_pem_public_key
        from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

        normalized = public_key.replace("\\n", "\n")
        key = load_pem_public_key(normalized.encode())
        if not isinstance(key, RSAPublicKey) or key.key_size < 2048:
            raise ValueError
        claims = jwt.decode(
            token,
            normalized,
            algorithms=[_ALGORITHM],
            issuer=_ISSUER,
            audience=_AUDIENCE,
            options={"require_exp": True, "require_iat": True, "require_sub": True},
        )
        expected = {
            "sub", "service_sub", "type", "iss", "aud", "iat", "exp", "jti",
            "event_id", "job_id", "meeting_id", "transcript_id", "reason",
            "schema_version", "cleanup_generation", "event_type", "collection",
            "embedding_provider", "embedding_model", "embedding_model_digest",
            "embedding_dimensions",
        }
        now = int(datetime.now(timezone.utc).timestamp())
        issued, expires = claims.get("iat"), claims.get("exp")
        expected_values = {
            "type": _AUTHORIZATION_TYPE,
            "service_sub": "meeting-service",
            "event_id": str(envelope.event_id),
            "job_id": str(envelope.job_id),
            "meeting_id": str(envelope.meeting_id),
            "transcript_id": (
                str(envelope.transcript_id) if envelope.transcript_id is not None else None
            ),
            "reason": envelope.reason.value,
            "schema_version": envelope.schema_version,
            "cleanup_generation": envelope.cleanup_generation,
            "event_type": TRANSCRIPT_CLEANUP_EVENT_TYPE,
            "collection": TRANSCRIPT_CLEANUP_COLLECTION,
            "embedding_provider": TRANSCRIPT_CLEANUP_PROVIDER,
            "embedding_model": TRANSCRIPT_CLEANUP_MODEL,
            "embedding_model_digest": TRANSCRIPT_CLEANUP_MODEL_DIGEST,
            "embedding_dimensions": TRANSCRIPT_CLEANUP_DIMENSIONS,
        }
        if (
            set(claims) != expected
            or envelope.cleanup_generation != TRANSCRIPT_CLEANUP_GENERATION
            or any(claims.get(name) != value for name, value in expected_values.items())
            or type(issued) is not int
            or type(expires) is not int
            or issued > now + 5
            or expires <= issued
            or expires - issued > max_age_seconds
        ):
            raise JWTError("Invalid transcript cleanup authorization.")
        UUID(claims["jti"])
        return UUID(claims["sub"])
    except Exception:
        raise TranscriptIndexCleanupAuthorizationError(
            "Transcript cleanup authorization is invalid."
        ) from None


__all__ = [
    "TranscriptIndexCleanupAuthorizationError",
    "issue_transcript_index_cleanup_authorization",
    "verify_transcript_index_cleanup_authorization",
]
