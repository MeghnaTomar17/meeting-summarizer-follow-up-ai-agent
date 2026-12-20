"""Synchronous Search Service orchestration for persisted transcript indexing."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
from time import monotonic
from uuid import UUID

from app.config.settings import SearchSettings
from chunking.contracts import TranscriptIndexScope
from chunking.transcript_chunker import TranscriptChunker
from embeddings.contracts import EmbeddingModelIdentity
from embeddings.service import EmbeddingService
from indexing.pipeline import TranscriptIndexingPipeline
from retrieval.errors import IndexingAuthorizationWindowError, SemanticSearchUnavailableError
from shared.exceptions.common import ValidationError
from shared.schemas.transcript_indexing import (
    TranscriptIndexSource,
    TranscriptIndexingResult,
)
from vectorstore.qdrant_store import QdrantVectorRepository

_logger = logging.getLogger(__name__)


class TranscriptIndexingService:
    """Prepare a complete embedding batch before replacing its Qdrant projection."""

    def __init__(
        self,
        embedding_service: EmbeddingService,
        repository: QdrantVectorRepository,
        settings: SearchSettings,
        *,
        chunker: TranscriptChunker | None = None,
    ) -> None:
        self._embedding_service = embedding_service
        self._repository = repository
        self._pipeline = TranscriptIndexingPipeline(
            chunker=chunker or TranscriptChunker(settings.transcript_chunk_max_characters),
            embedding_service=embedding_service,
            embedding_model=EmbeddingModelIdentity(
                provider=settings.embedding_provider,
                model=settings.embedding_model,
                dimensions=settings.embedding_dimensions,
            ),
        )

    async def index(
        self,
        source: TranscriptIndexSource,
        *,
        meeting_id: UUID,
        owner_id: UUID,
        source_eligibility_check: Callable[[], Awaitable[bool]] | None = None,
        embedding_deadline_seconds: float | None = None,
    ) -> TranscriptIndexingResult:
        """Validate source identity, prepare all vectors, then replace the transcript."""
        entered = monotonic()
        try:
            transcript_meeting_id = UUID(source.transcript.meeting_id)
            transcript_id = UUID(source.transcript.id)
            if transcript_meeting_id != meeting_id:
                raise ValidationError("Transcript does not match the requested meeting.")
            scope = TranscriptIndexScope(
                meeting_id=meeting_id,
                transcript_id=transcript_id,
                owner_id=owner_id,
                organization_id=source.organization_id,
            )
        except (ValueError, TypeError):
            raise ValidationError("Transcript source identity is invalid.") from None

        if source_eligibility_check is not None:
            try:
                if not await source_eligibility_check():
                    raise ValidationError("Transcript is no longer an eligible source.")
            except ValidationError:
                raise
            except Exception:
                raise SemanticSearchUnavailableError() from None

        # Time already spent (the pre-embedding source check is an HTTP call) counts against the window.
        remaining = (
            None if embedding_deadline_seconds is None
            else embedding_deadline_seconds - (monotonic() - entered)
        )
        if remaining is not None and remaining <= 0:
            # The signed authorization is already (nearly) spent: do not start embedding.
            raise IndexingAuthorizationWindowError()
        try:
            try:
                # The embedding stage cannot be re-authorized mid-flight, and the post-embedding
                # source re-check must still be authorized. Stop before the window closes instead
                # of burning the whole HTTP budget on work that would be rejected. Nothing has
                # been written to the vector store at this point.
                async with asyncio.timeout(remaining):
                    batch = await self._pipeline.prepare(source.transcript, scope=scope)
            except TimeoutError:
                _logger.warning("transcript_indexing_authorization_window_exceeded")
                raise IndexingAuthorizationWindowError() from None
            if source_eligibility_check is not None:
                try:
                    if not await source_eligibility_check():
                        raise ValidationError("Transcript is no longer an eligible source.")
                except ValidationError:
                    raise
                except Exception:
                    raise SemanticSearchUnavailableError() from None
            await self._repository.initialize_collection()
            await self._repository.upsert_transcript_batch(batch)
            if source_eligibility_check is not None:
                # Close the remaining race where deletion/supersession happens
                # after the pre-write check but before Qdrant accepts the upsert.
                try:
                    still_current = await source_eligibility_check()
                except ValidationError:
                    raise
                except Exception:
                    # The write already happened and cannot be confirmed (for example the signed
                    # authorization expired): never leave unverified vectors queryable.
                    try:
                        await self._repository.delete_transcript(
                            owner_id=owner_id, meeting_id=meeting_id, transcript_id=transcript_id,
                        )
                    except Exception:  # noqa: BLE001 - cleanup is best effort; the retry replaces it
                        _logger.error("transcript_indexing_unverified_cleanup_failed")
                    raise SemanticSearchUnavailableError() from None
                if not still_current:
                    await self._repository.delete_transcript(
                        owner_id=owner_id,
                        meeting_id=meeting_id,
                        transcript_id=transcript_id,
                    )
                    raise ValidationError("Transcript is no longer an eligible source.")
        except (ValidationError, IndexingAuthorizationWindowError):
            raise
        except Exception as error:
            _logger.error("transcript_indexing_failed error_type=%s", type(error).__name__)
            raise SemanticSearchUnavailableError() from None

        return TranscriptIndexingResult(
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            status="empty" if batch.is_empty else "indexed",
            chunk_count=len(batch.records),
        )

    async def aclose(self) -> None:
        """Release request-scoped provider and Qdrant clients."""
        failures = []
        for adapter in (self._embedding_service, self._repository):
            try:
                await adapter.aclose()
            except Exception as error:
                failures.append(type(error).__name__)
        if failures:
            _logger.error("transcript_indexing_close_failed error_types=%s", failures)
            raise SemanticSearchUnavailableError() from None


__all__ = ["TranscriptIndexingService"]
