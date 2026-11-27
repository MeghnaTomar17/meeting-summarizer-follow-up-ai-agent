"""
Purpose: Transcript retrieval and ingestion routes.
Future responsibilities: Segment storage, STT callback webhooks.
Service ownership: meeting-service.

NOTE: Semantic/text chunking for embeddings and RAG is owned by search-service
(see search-service/chunking/). This service stores transcript segments and metadata only.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status
from fastapi.security import HTTPAuthorizationCredentials

from app.auth.dependencies import get_authenticated_user_id
from app.routes.meetings import get_meeting_service
from app.services.meeting_service import MeetingService
from app.config.settings import MeetingSettings, get_settings
from app.auth.dependencies import security
from shared.schemas.transcript import TranscriptBase, TranscriptInDB, TranscriptWrite
from shared.schemas.transcript_indexing import (
    TranscriptIndexSource,
    TranscriptSourceValidationRequest,
    TranscriptSourceValidationResponse,
    TranscriptIndexingEligibilityRequest,
    TranscriptIndexingEligibilityResponse,
)
from shared.security.transcript_indexing_authorization import (
    TranscriptIndexingAuthorizationError,
    verify_transcript_indexing_authorization,
)
from shared.exceptions.common import UnauthorizedError

router = APIRouter(prefix="/meetings", tags=["transcripts"])


@router.post(
    "/internal/transcript-indexing/current-source",
    response_model=TranscriptIndexingEligibilityResponse,
)
async def validate_internal_index_source(
    payload: TranscriptIndexingEligibilityRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    settings: MeetingSettings = Depends(get_settings),
    service: MeetingService = Depends(get_meeting_service),
) -> TranscriptIndexingEligibilityResponse:
    """Revalidate exactly one AI-signed indexing source; no caller owner field."""
    key = settings.background_job_verification_public_key
    if credentials is None or credentials.scheme.lower() != "bearer" or key is None:
        raise UnauthorizedError()
    try:
        owner_id = verify_transcript_indexing_authorization(
            credentials.credentials,
            payload.envelope,
            public_key=key.get_secret_value(),
        )
    except (TranscriptIndexingAuthorizationError, ValueError):
        raise UnauthorizedError() from None
    return await service.validate_current_transcript_index_job(
        payload.envelope, owner_id
    )


@router.post(
    "/search-source-validation",
    response_model=TranscriptSourceValidationResponse,
)
async def validate_search_sources(
    payload: TranscriptSourceValidationRequest,
    authenticated_user_id: UUID = Depends(get_authenticated_user_id),
    service: MeetingService = Depends(get_meeting_service),
) -> TranscriptSourceValidationResponse:
    """Return only current transcript revisions owned by the verified user."""
    return await service.validate_current_transcript_sources(
        payload.references, authenticated_user_id
    )


@router.post(
    "/{meeting_id}/transcript",
    response_model=TranscriptInDB,
    status_code=status.HTTP_201_CREATED,
)
async def create_transcript(
    meeting_id: str,
    payload: TranscriptWrite,
    authenticated_user_id: UUID = Depends(get_authenticated_user_id),
    service: MeetingService = Depends(get_meeting_service),
) -> TranscriptInDB:
    """Create a meeting transcript using the authoritative path meeting ID."""
    return await service.create_transcript(
        TranscriptBase(
            meeting_id=meeting_id,
            segments=payload.segments,
            language=payload.language,
        ),
        authenticated_user_id,
    )


@router.get("/{meeting_id}/transcript", response_model=TranscriptInDB)
async def get_transcript(
    meeting_id: str,
    authenticated_user_id: UUID = Depends(get_authenticated_user_id),
    service: MeetingService = Depends(get_meeting_service),
) -> TranscriptInDB:
    """Return a meeting transcript through the meeting application service."""
    return await service.get_transcript(meeting_id, authenticated_user_id)


@router.get(
    "/{meeting_id}/transcript/index-source",
    response_model=TranscriptIndexSource,
)
async def get_transcript_index_source(
    meeting_id: str,
    authenticated_user_id: UUID = Depends(get_authenticated_user_id),
    service: MeetingService = Depends(get_meeting_service),
) -> TranscriptIndexSource:
    """Return indexing input only to a principal authorized for this meeting."""
    return await service.get_transcript_index_source(meeting_id, authenticated_user_id)


@router.put("/{meeting_id}/transcript", response_model=TranscriptInDB)
async def replace_transcript(
    meeting_id: str,
    payload: TranscriptWrite,
    authenticated_user_id: UUID = Depends(get_authenticated_user_id),
    service: MeetingService = Depends(get_meeting_service),
) -> TranscriptInDB:
    """Replace an existing meeting transcript through the application service."""
    return await service.replace_transcript(
        meeting_id,
        segments=payload.segments,
        language=payload.language,
        authenticated_user_id=authenticated_user_id,
    )
