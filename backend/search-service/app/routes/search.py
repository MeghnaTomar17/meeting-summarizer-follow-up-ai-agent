"""Authenticated Search Service retrieval route."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials

from app.auth.dependencies import (
    get_authenticated_user_id,
    security,
    verify_cleanup_owner_id,
    verify_indexing_owner_id,
)
from app.config.settings import SearchSettings, get_settings
from app.dependencies import (
    get_meeting_source_eligibility_client,
    get_qdrant_vector_repository,
    get_semantic_search_service,
    get_transcript_indexing_service,
)
from indexing.meeting_source_eligibility import MeetingSourceEligibilityClient
from indexing.service import TranscriptIndexingService
from retrieval.contracts import (
    SearchAuthorizationScope,
    SemanticSearchRequest,
    SemanticSearchResponse,
)
from retrieval.semantic_search import SemanticSearch
from shared.security.transcript_indexing_authorization import authorization_seconds_remaining
from shared.schemas.transcript_indexing import (
    TranscriptIndexSource,
    TranscriptIndexingExecutionRequest,
    TranscriptIndexingResult,
)
from shared.schemas.transcript_indexing_job import (
    TRANSCRIPT_INDEX_GENERATION,
    TRANSCRIPT_INDEX_COLLECTION,
    TRANSCRIPT_INDEX_DIMENSIONS,
    TRANSCRIPT_INDEX_MODEL,
    TRANSCRIPT_INDEX_MODEL_DIGEST,
)
from shared.schemas.transcript_index_cleanup_job import (
    TRANSCRIPT_CLEANUP_COLLECTION,
    TRANSCRIPT_CLEANUP_DIMENSIONS,
    TRANSCRIPT_CLEANUP_EVENT_TYPE,
    TRANSCRIPT_CLEANUP_GENERATION,
    TRANSCRIPT_CLEANUP_MODEL,
    TRANSCRIPT_CLEANUP_MODEL_DIGEST,
    TRANSCRIPT_CLEANUP_PROVIDER,
    TranscriptIndexCleanupExecutionRequest,
    TranscriptIndexCleanupReason,
    TranscriptIndexCleanupResult,
)
from vectorstore.qdrant_store import QdrantVectorRepository

# Time kept back from a job authorization for the two source re-checks and the vector write.
INDEX_AUTHORIZATION_RESERVE_SECONDS = 15.0

router = APIRouter(prefix="/search", tags=["search"])


@router.post("", response_model=SemanticSearchResponse)
async def semantic_search(
    payload: SemanticSearchRequest,
    user_id: UUID = Depends(get_authenticated_user_id),
    service: SemanticSearch = Depends(get_semantic_search_service),
) -> SemanticSearchResponse:
    """Search only chunks owned by the user asserted in the signed principal."""
    return await service.search(
        payload,
        scope=SearchAuthorizationScope(owner_id=user_id),
    )


@router.post("/meetings/{meeting_id}/index", response_model=TranscriptIndexingResult)
async def index_meeting_transcript(
    meeting_id: UUID,
    source: TranscriptIndexSource,
    user_id: UUID = Depends(get_authenticated_user_id),
    service: TranscriptIndexingService = Depends(get_transcript_indexing_service),
) -> TranscriptIndexingResult:
    """Index a Gateway-fetched persisted transcript under the signed owner."""
    return await service.index(source, meeting_id=meeting_id, owner_id=user_id)


@router.post("/internal/transcript-indexing/jobs", response_model=TranscriptIndexingResult)
async def execute_transcript_index_job(
    payload: TranscriptIndexingExecutionRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    settings: SearchSettings = Depends(get_settings),
    service: TranscriptIndexingService = Depends(get_transcript_indexing_service),
    source_eligibility_client: MeetingSourceEligibilityClient = Depends(
        get_meeting_source_eligibility_client
    ),
) -> TranscriptIndexingResult:
    """Index only the source bound to an AI-signed, purpose-specific job."""
    try:
        owner_id = verify_indexing_owner_id(credentials, payload.envelope, settings)
    except Exception:
        from shared.exceptions.common import UnauthorizedError

        raise UnauthorizedError() from None
    if (
        payload.envelope.schema_version != 1
        or payload.envelope.embedding_generation != TRANSCRIPT_INDEX_GENERATION
        or settings.embedding_provider != "ollama"
        or settings.embedding_model != TRANSCRIPT_INDEX_MODEL
        or settings.embedding_dimensions != TRANSCRIPT_INDEX_DIMENSIONS
        or settings.embedding_model_digest != TRANSCRIPT_INDEX_MODEL_DIGEST
        or settings.qdrant_collection_name != TRANSCRIPT_INDEX_COLLECTION
    ):
        from shared.exceptions.common import ValidationError

        raise ValidationError("Transcript indexing identity is not supported.")
    try:
        if credentials is None or credentials.scheme.lower() != "bearer":
            from shared.exceptions.common import UnauthorizedError

            raise UnauthorizedError()
        remaining = authorization_seconds_remaining(credentials.credentials)
        result = await service.index(
            payload.source,
            meeting_id=payload.envelope.meeting_id,
            owner_id=owner_id,
            source_eligibility_check=lambda: source_eligibility_client.is_current(
                payload.envelope, credentials.credentials
            ),
            # Leave time for the pre-write check, the upsert and the post-write check.
            embedding_deadline_seconds=(
                None if remaining is None else remaining - INDEX_AUTHORIZATION_RESERVE_SECONDS
            ),
        )
    except Exception:
        # Service errors are already sanitized; don't reflect request bodies.
        raise
    if (
        result.meeting_id != payload.envelope.meeting_id
        or result.transcript_id != payload.envelope.transcript_id
    ):
        from shared.exceptions.common import ServiceUnavailableError

        raise ServiceUnavailableError("Transcript indexing result is invalid.") from None
    return result


@router.post(
    "/internal/transcript-index-cleanup/jobs",
    response_model=TranscriptIndexCleanupResult,
)
async def execute_transcript_cleanup_job(
    payload: TranscriptIndexCleanupExecutionRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    settings: SearchSettings = Depends(get_settings),
    repository: QdrantVectorRepository = Depends(get_qdrant_vector_repository),
) -> TranscriptIndexCleanupResult:
    """Delete one signed owner/meeting/revision scope in the configured collection."""
    try:
        owner_id = verify_cleanup_owner_id(credentials, payload.envelope, settings)
    except Exception:
        from shared.exceptions.common import UnauthorizedError

        raise UnauthorizedError() from None
    if (
        payload.envelope.schema_version != 1
        or payload.envelope.cleanup_generation != TRANSCRIPT_CLEANUP_GENERATION
        or settings.embedding_provider != TRANSCRIPT_CLEANUP_PROVIDER
        or settings.embedding_model != TRANSCRIPT_CLEANUP_MODEL
        or settings.embedding_dimensions != TRANSCRIPT_CLEANUP_DIMENSIONS
        or settings.embedding_model_digest != TRANSCRIPT_CLEANUP_MODEL_DIGEST
        or settings.qdrant_collection_name != TRANSCRIPT_CLEANUP_COLLECTION
        or settings.qdrant_distance_metric != "Cosine"
    ):
        from shared.exceptions.common import ValidationError

        raise ValidationError("Transcript cleanup identity is not supported.")

    await repository.initialize_collection()
    envelope = payload.envelope
    if envelope.reason is TranscriptIndexCleanupReason.MEETING_DELETED:
        if envelope.transcript_id is not None:
            from shared.exceptions.common import ValidationError

            raise ValidationError("Meeting cleanup requires an exact meeting scope.")
        await repository.delete_meeting(owner_id=owner_id, meeting_id=envelope.meeting_id)
    else:
        if envelope.transcript_id is None:
            from shared.exceptions.common import ValidationError

            raise ValidationError("Revision cleanup requires an exact transcript scope.")
        await repository.delete_transcript(
            owner_id=owner_id,
            meeting_id=envelope.meeting_id,
            transcript_id=envelope.transcript_id,
        )
    return TranscriptIndexCleanupResult(
        event_id=envelope.event_id,
        job_id=envelope.job_id,
        meeting_id=envelope.meeting_id,
        transcript_id=envelope.transcript_id,
        reason=envelope.reason,
        status="deleted",
    )
