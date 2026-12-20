"""Purpose-bound authorization for transcript indexing worker messages."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from jose import jwt
from jose.exceptions import JWTError

from shared.schemas.transcript_indexing_job import TranscriptIndexingJobEnvelope

_AUTHORIZATION_TYPE = "transcript_indexing_job_authorization"
_ISSUER = "ai-service"
_AUDIENCE = "mannerai-worker:transcript-indexing"
_ALGORITHM = "RS256"
_MAX_TTL_SECONDS = 120


class TranscriptIndexingAuthorizationError(ValueError):
    """The signed transcript-index identity is invalid or mismatched."""


def issue_transcript_indexing_authorization(
    envelope: TranscriptIndexingJobEnvelope,
    owner_id: UUID,
    *,
    private_key: str,
    service_subject: str = "meeting-service",
    expires_seconds: int = _MAX_TTL_SECONDS,
) -> str:
    if (
        not isinstance(owner_id, UUID)
        or service_subject != "meeting-service"
        or type(expires_seconds) is not int
        or not 1 <= expires_seconds <= _MAX_TTL_SECONDS
    ):
        raise TranscriptIndexingAuthorizationError("Indexing authorization could not be issued.")
    try:
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

        key = load_pem_private_key(private_key.replace("\\n", "\n").encode(), password=None)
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
            "transcript_id": str(envelope.transcript_id),
            "schema_version": envelope.schema_version,
            "embedding_generation": envelope.embedding_generation,
        }
        return jwt.encode(claims, private_key.replace("\\n", "\n"), algorithm=_ALGORITHM)
    except Exception:
        raise TranscriptIndexingAuthorizationError("Indexing authorization could not be issued.") from None


def verify_transcript_indexing_authorization(
    token: str,
    envelope: TranscriptIndexingJobEnvelope,
    *,
    public_key: str,
    max_age_seconds: int = _MAX_TTL_SECONDS,
) -> UUID:
    if not isinstance(token, str) or not token or type(max_age_seconds) is not int or not 1 <= max_age_seconds <= _MAX_TTL_SECONDS:
        raise TranscriptIndexingAuthorizationError("Indexing authorization is invalid.")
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
            "sub", "service_sub", "type", "iss", "aud", "iat", "exp", "jti", "event_id",
            "job_id", "meeting_id", "transcript_id", "schema_version", "embedding_generation",
        }
        now = int(datetime.now(timezone.utc).timestamp())
        issued, expires = claims.get("iat"), claims.get("exp")
        if (
            set(claims) != expected
            or claims.get("type") != _AUTHORIZATION_TYPE
            or claims.get("service_sub") != "meeting-service"
            or type(issued) is not int
            or type(expires) is not int
            or issued > now + 5
            or expires <= issued
            or expires - issued > max_age_seconds
        ):
            raise JWTError("Invalid indexing authorization.")
        for name in ("event_id", "job_id", "meeting_id", "transcript_id"):
            if claims.get(name) != str(getattr(envelope, name)):
                raise JWTError("Indexing authorization identity mismatch.")
        if (
            claims.get("schema_version") != envelope.schema_version
            or claims.get("embedding_generation") != envelope.embedding_generation
        ):
            raise JWTError("Indexing authorization generation mismatch.")
        UUID(claims["jti"])
        return UUID(claims["sub"])
    except Exception:
        raise TranscriptIndexingAuthorizationError("Indexing authorization is invalid.") from None


def authorization_seconds_remaining(token: str) -> float | None:
    """Seconds until a token that has *already been verified* expires, or ``None``.

    Reads the ``exp`` claim without re-verifying; call only after
    ``verify_transcript_indexing_authorization`` succeeded for the same token.
    """
    try:
        expires = jwt.get_unverified_claims(token).get("exp")
    except Exception:
        return None
    if type(expires) is not int:
        return None
    return expires - datetime.now(timezone.utc).timestamp()


__all__ = [
    "authorization_seconds_remaining",
    "TranscriptIndexingAuthorizationError",
    "issue_transcript_indexing_authorization",
    "verify_transcript_indexing_authorization",
]
