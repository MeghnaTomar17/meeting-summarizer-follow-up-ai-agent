"""Transactional registration for revision-bound transcript-index jobs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models.transcript import Transcript
from shared.database.models.transcript_index_job import TranscriptIndexJobRecord
from shared.database.models.job_outbox_event import JobOutboxEvent
from app.repositories.transcript_index_cleanup_job_repository import (
    TranscriptIndexCleanupJobRepository,
)
from shared.schemas.transcript_index_cleanup_job import TRANSCRIPT_CLEANUP_GENERATION
from shared.schemas.transcript_indexing_job import (
    TRANSCRIPT_INDEX_GENERATION,
    TRANSCRIPT_INDEXING_EVENT_TYPE,
    TranscriptIndexingJobEnvelope,
    transcript_indexing_event_id,
)
from shared.jobs.outbox_policy import outbox_retry_delay

_INDEX_JOB_MAX_ATTEMPTS = 3
_INDEX_JOB_RETRY_BASE_SECONDS = 2
_INDEX_JOB_RETRY_MAX_SECONDS = 60


@dataclass(frozen=True)
class TranscriptIndexJobClaim:
    record: TranscriptIndexJobRecord
    lease_token: UUID


@dataclass(frozen=True)
class TranscriptIndexJobDeferred:
    retry_after_seconds: float
    status: str


class TranscriptIndexJobIdentityError(ValueError):
    """Signed job identity does not match durable Meeting Service records."""


class TranscriptIndexJobRepository:
    """Create one stable job per source revision and embedding generation.

    The caller owns the transaction. This repository never commits. These
    records and their typed outbox event atomically in the caller's transaction.
    """

    def __init__(self, session: AsyncSession, *, cleanup_repository=None) -> None:
        self._session = session
        self._cleanup_repository = cleanup_repository

    async def status_for_source(
        self, *, owner_id: UUID, meeting_id: UUID, transcript_id: UUID
    ) -> TranscriptIndexJobRecord | None:
        """Return the current generation's persisted status for an authorized source."""
        return await self._session.scalar(
            select(TranscriptIndexJobRecord)
            .where(
                TranscriptIndexJobRecord.owner_id == owner_id,
                TranscriptIndexJobRecord.meeting_id == meeting_id,
                TranscriptIndexJobRecord.transcript_id == transcript_id,
                TranscriptIndexJobRecord.embedding_generation == TRANSCRIPT_INDEX_GENERATION,
            )
            .limit(1)
        )

    async def fence_meeting_jobs(self, meeting_id: UUID, *, deleted_at: datetime) -> int:
        """Fence queued/running index jobs when their source meeting is tombstoned."""
        result = await self._session.execute(
            update(TranscriptIndexJobRecord)
            .where(
                TranscriptIndexJobRecord.meeting_id == meeting_id,
                TranscriptIndexJobRecord.status.in_(("pending", "running")),
            )
            .values(
                status="superseded",
                completed_at=deleted_at,
                next_attempt_at=None,
                lease_token=None,
                lease_expires_at=None,
            )
        )
        return int(getattr(result, "rowcount", 0) or 0)

    async def register_for_revision(
        self,
        *,
        owner_id: UUID,
        meeting_id: UUID,
        transcript_id: UUID,
        revision_number: int,
        embedding_generation: str,
    ) -> TranscriptIndexJobRecord:
        if revision_number < 1:
            raise ValueError("Transcript revision number must be positive.")
        now = datetime.now(timezone.utc)
        # A newly persisted revision fences queued/running work for all earlier
        # revisions. Late workers cannot complete those rows as current work.
        old_revision_ids = select(Transcript.id).where(
            Transcript.meeting_id == meeting_id,
            Transcript.revision_number < revision_number,
        )
        old_transcripts = (
            await self._session.scalars(
                select(Transcript)
                .where(
                    Transcript.meeting_id == meeting_id,
                    Transcript.revision_number < revision_number,
                )
                .order_by(Transcript.revision_number.asc(), Transcript.id.asc())
            )
        ).all()
        cleanup_repository = self._cleanup_repository or TranscriptIndexCleanupJobRepository(
            self._session
        )
        for old_transcript in old_transcripts:
            await cleanup_repository.register_revision_superseded(
                owner_id=owner_id,
                meeting_id=meeting_id,
                transcript_id=old_transcript.id,
                cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
            )
        await self._session.execute(
            update(TranscriptIndexJobRecord)
            .where(
                TranscriptIndexJobRecord.meeting_id == meeting_id,
                TranscriptIndexJobRecord.transcript_id.in_(old_revision_ids),
                TranscriptIndexJobRecord.status != "superseded",
            )
            .values(
                status="superseded",
                completed_at=now,
                next_attempt_at=None,
                lease_token=None,
                lease_expires_at=None,
            )
        )

        job_id = TranscriptIndexJobRecord.deterministic_job_id(
            owner_id, meeting_id, transcript_id, embedding_generation
        )
        await self._session.execute(
            insert(TranscriptIndexJobRecord)
            .values(
                job_id=job_id,
                meeting_id=meeting_id,
                transcript_id=transcript_id,
                owner_id=owner_id,
                embedding_generation=embedding_generation,
                status="pending",
                attempt_count=0,
                max_attempts=3,
            )
            .on_conflict_do_nothing(
                constraint="uq_transcript_index_jobs_source_generation"
            )
        )
        record = await self._session.scalar(
            select(TranscriptIndexJobRecord)
            .where(
                TranscriptIndexJobRecord.meeting_id == meeting_id,
                TranscriptIndexJobRecord.transcript_id == transcript_id,
                TranscriptIndexJobRecord.embedding_generation == embedding_generation,
            )
            .with_for_update()
        )
        if (
            record is None
            or record.job_id != job_id
            or record.owner_id != owner_id
        ):
            raise ValueError("Transcript index job identity conflicts with persisted ownership.")
        event_id = transcript_indexing_event_id(record.job_id)
        envelope = TranscriptIndexingJobEnvelope(
            event_id=event_id,
            job_id=record.job_id,
            meeting_id=record.meeting_id,
            transcript_id=record.transcript_id,
            schema_version=1,
            embedding_generation=record.embedding_generation,
        )
        await self._session.execute(
            insert(JobOutboxEvent)
            .values(
                id=event_id,
                job_id=record.job_id,
                processing_job_id=None,
                transcript_index_job_id=record.job_id,
                owner_id=record.owner_id,
                event_type=TRANSCRIPT_INDEXING_EVENT_TYPE,
                payload=envelope.model_dump(mode="json"),
                status="pending",
                attempt_count=0,
                ambiguity_recovery_count=0,
            )
            .on_conflict_do_nothing(index_elements=[JobOutboxEvent.job_id])
        )
        persisted_event = await self._session.scalar(
            select(JobOutboxEvent).where(JobOutboxEvent.job_id == record.job_id)
        )
        if (
            persisted_event is None
            or persisted_event.id != event_id
            or persisted_event.owner_id != owner_id
            or persisted_event.event_type != TRANSCRIPT_INDEXING_EVENT_TYPE
            or persisted_event.payload != envelope.model_dump(mode="json")
        ):
            raise ValueError("Transcript index outbox identity conflicts with persisted ownership.")
        return record

    async def claim(
        self,
        *,
        envelope: TranscriptIndexingJobEnvelope,
        owner_id: UUID,
        now: datetime,
        lease_seconds: int = 900,
    ) -> TranscriptIndexJobClaim | TranscriptIndexJobDeferred | None:
        """Claim only the current persisted source and its published event identity."""
        if now.tzinfo is None or now.utcoffset() is None or type(lease_seconds) is not int or not 1 <= lease_seconds <= 1800:
            raise ValueError("Transcript index lease parameters are invalid.")
        record = await self._session.scalar(
            select(TranscriptIndexJobRecord)
            .where(TranscriptIndexJobRecord.job_id == envelope.job_id)
            .with_for_update()
        )
        event = await self._session.scalar(
            select(JobOutboxEvent).where(
                JobOutboxEvent.id == envelope.event_id,
                JobOutboxEvent.job_id == envelope.job_id,
                JobOutboxEvent.transcript_index_job_id == envelope.job_id,
                JobOutboxEvent.owner_id == owner_id,
                JobOutboxEvent.event_type == TRANSCRIPT_INDEXING_EVENT_TYPE,
            )
        )
        if (
            record is None
            or event is None
            or record.owner_id != owner_id
            or record.meeting_id != envelope.meeting_id
            or record.transcript_id != envelope.transcript_id
            or record.embedding_generation != envelope.embedding_generation
            or event.payload != envelope.model_dump(mode="json")
        ):
            raise TranscriptIndexJobIdentityError("Transcript indexing job identity is not registered.")
        latest_number = await self._session.scalar(
            select(func.max(Transcript.revision_number)).where(
                Transcript.meeting_id == record.meeting_id
            )
        )
        source = await self._session.scalar(
            select(Transcript).where(Transcript.id == record.transcript_id)
        )
        if source is None or source.revision_number != latest_number:
            if record.status != "superseded":
                record.status = "superseded"
                record.completed_at = now
                record.next_attempt_at = None
                record.lease_token = None
                record.lease_expires_at = None
                await self._session.flush()
            return None
        if record.status in {"completed", "failed", "superseded"}:
            return None
        if record.next_attempt_at is not None and record.next_attempt_at > now:
            return TranscriptIndexJobDeferred(
                max(1.0, (record.next_attempt_at - now).total_seconds()), record.status
            )
        if record.status == "running" and record.lease_expires_at is not None and record.lease_expires_at > now:
            return TranscriptIndexJobDeferred(
                max(1.0, (record.lease_expires_at - now).total_seconds()), record.status
            )
        if record.attempt_count >= record.max_attempts:
            record.status = "failed"
            record.failure_category = "attempts_exhausted"
            record.failure_message = "Transcript indexing attempts are exhausted."
            record.completed_at = now
            record.next_attempt_at = None
            record.lease_token = None
            record.lease_expires_at = None
            await self._session.flush()
            return None
        token = uuid4()
        record.status = "running"
        record.attempt_count += 1
        record.started_at = record.started_at or now
        record.last_attempt_at = now
        record.completed_at = None
        record.next_attempt_at = None
        record.lease_token = token
        record.lease_expires_at = now + timedelta(seconds=lease_seconds)
        await self._session.flush()
        return TranscriptIndexJobClaim(record=record, lease_token=token)

    async def complete(
        self, *, job_id: UUID, lease_token: UUID, completed_at: datetime
    ) -> bool:
        if completed_at.tzinfo is None or completed_at.utcoffset() is None:
            raise ValueError("Completion time must be timezone-aware.")
        record = await self._session.scalar(
            select(TranscriptIndexJobRecord)
            .where(
                TranscriptIndexJobRecord.job_id == job_id,
                TranscriptIndexJobRecord.status == "running",
                TranscriptIndexJobRecord.lease_token == lease_token,
                TranscriptIndexJobRecord.lease_expires_at > completed_at,
            )
            .with_for_update()
        )
        if record is None:
            return False
        latest_number = await self._session.scalar(
            select(func.max(Transcript.revision_number)).where(
                Transcript.meeting_id == record.meeting_id
            )
        )
        source = await self._session.scalar(
            select(Transcript).where(Transcript.id == record.transcript_id)
        )
        if source is None or source.revision_number != latest_number:
            record.status = "superseded"
            record.failure_category = None
            record.failure_message = None
        else:
            record.status = "completed"
            record.failure_category = None
            record.failure_message = None
        record.completed_at = completed_at
        record.next_attempt_at = None
        record.lease_token = None
        record.lease_expires_at = None
        await self._session.flush()
        return record.status == "completed"

    async def fail(
        self,
        *,
        job_id: UUID,
        lease_token: UUID,
        failed_at: datetime,
        category: str,
        retryable: bool,
    ) -> bool:
        if failed_at.tzinfo is None or failed_at.utcoffset() is None:
            raise ValueError("Failure time must be timezone-aware.")
        if category not in {"search_unavailable", "source_unavailable", "indexing_invalid", "attempts_exhausted", "authorization_window_exceeded"}:
            raise ValueError("Transcript indexing failure category is invalid.")
        record = await self._session.scalar(
            select(TranscriptIndexJobRecord)
            .where(
                TranscriptIndexJobRecord.job_id == job_id,
                TranscriptIndexJobRecord.status == "running",
                TranscriptIndexJobRecord.lease_token == lease_token,
                TranscriptIndexJobRecord.lease_expires_at > failed_at,
            )
            .with_for_update()
        )
        if record is None:
            return False
        record.failure_category = category
        record.failure_message = "Transcript indexing could not be completed."
        record.lease_token = None
        record.lease_expires_at = None
        if retryable and record.attempt_count < record.max_attempts:
            delay = outbox_retry_delay(
                record.attempt_count,
                base_seconds=_INDEX_JOB_RETRY_BASE_SECONDS,
                maximum_seconds=_INDEX_JOB_RETRY_MAX_SECONDS,
            )
            record.status = "pending"
            record.completed_at = None
            record.next_attempt_at = failed_at + timedelta(seconds=delay)
        else:
            record.status = "failed"
            record.completed_at = failed_at
            record.next_attempt_at = None
        await self._session.flush()
        return True


__all__ = ["TranscriptIndexJobRepository"]
