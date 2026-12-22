"""Verify short-lived Gateway-signed principals addressed to Search Service."""

from __future__ import annotations

from uuid import UUID

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import PyJWTError as JWTError

from app.config.settings import SearchSettings, get_settings
from shared.exceptions.common import UnauthorizedError
from shared.security.internal_principal import (
    SEARCH_SERVICE_AUDIENCE,
    verify_internal_principal,
)
from shared.schemas.transcript_indexing_job import TranscriptIndexingJobEnvelope
from shared.security.transcript_indexing_authorization import (
    TranscriptIndexingAuthorizationError,
    verify_transcript_indexing_authorization,
)
from shared.schemas.transcript_index_cleanup_job import TranscriptIndexCleanupEnvelope
from shared.security.transcript_index_cleanup_authorization import (
    TranscriptIndexCleanupAuthorizationError,
    verify_transcript_index_cleanup_authorization,
)

security = HTTPBearer(auto_error=False)


async def get_authenticated_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    settings: SearchSettings = Depends(get_settings),
) -> UUID:
    """Return the subject only after signature, issuer, expiry and audience checks."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError()
    try:
        return verify_internal_principal(
            credentials.credentials,
            public_key=settings.internal_principal_public_key,
            algorithm=settings.internal_principal_algorithm,
            issuer=settings.internal_principal_issuer,
            audience=SEARCH_SERVICE_AUDIENCE,
        )
    except (JWTError, ValueError):
        raise UnauthorizedError() from None


def verify_indexing_owner_id(
    credentials: HTTPAuthorizationCredentials | None,
    envelope: TranscriptIndexingJobEnvelope,
    settings: SearchSettings,
) -> UUID:
    """Verify the AI-owned, purpose-bound signature for one indexing job."""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or settings.background_job_verification_public_key is None
        or envelope is None
    ):
        raise UnauthorizedError()
    try:
        return verify_transcript_indexing_authorization(
            credentials.credentials,
            envelope,
            public_key=settings.background_job_verification_public_key.get_secret_value(),
        )
    except (TranscriptIndexingAuthorizationError, ValueError):
        raise UnauthorizedError() from None


def verify_cleanup_owner_id(
    credentials: HTTPAuthorizationCredentials | None,
    envelope: TranscriptIndexCleanupEnvelope,
    settings: SearchSettings,
) -> UUID:
    """Verify AI authority bound to one cleanup purpose and exact vector scope."""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or settings.background_job_verification_public_key is None
        or envelope is None
    ):
        raise UnauthorizedError()
    try:
        return verify_transcript_index_cleanup_authorization(
            credentials.credentials,
            envelope,
            public_key=settings.background_job_verification_public_key.get_secret_value(),
        )
    except (TranscriptIndexCleanupAuthorizationError, ValueError):
        raise UnauthorizedError() from None


__all__ = [
    "get_authenticated_user_id",
    "verify_indexing_owner_id",
    "verify_cleanup_owner_id",
    "security",
]
