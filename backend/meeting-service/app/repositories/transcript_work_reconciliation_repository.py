"""Bounded recovery of nonterminal transcript indexing and cleanup work."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models.job_outbox_event import JobOutboxEvent
from shared.database.models.meeting import Meeting
from shared.database.models.transcript import Transcript
from shared.database.models.transcript_index_cleanup_job import TranscriptIndexCleanupJobRecord
from shared.database.models.transcript_index_job import TranscriptIndexJobRecord
from shared.schemas.transcript_index_cleanup_job import (
    TRANSCRIPT_CLEANUP_EVENT_TYPE,
    TRANSCRIPT_CLEANUP_GENERATION,
    TranscriptIndexCleanupEnvelope,
    TranscriptIndexCleanupReason,
)
from shared.schemas.transcript_indexing_job import (
    TRANSCRIPT_INDEXING_EVENT_TYPE,
    TRANSCRIPT_INDEX_GENERATION,
    TranscriptIndexingJobEnvelope,
    transcript_indexing_event_id,
)

_MAX_RECONCILIATION_BATCH = 100


@dataclass(frozen=True)
class TranscriptWorkReconciliationResult:
    examined: int = 0
    indexing_requeued: int = 0
    cleanup_requeued: int = 0
    outbox_events_repaired: int = 0
    terminalized: int = 0


class TranscriptWorkReconciliationRepository:
    """Repair publication eligibility; the caller owns commit and session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def reconcile_once(
        self,
        *,
        now: datetime,
        batch_size: int,
        published_before: datetime | None = None,
    ) -> TranscriptWorkReconciliationResult:
        if (
            not isinstance(now, datetime)
            or now.tzinfo is None
            or now.utcoffset() is None
            or (
                published_before is not None
                and (
                    not isinstance(published_before, datetime)
                    or published_before.tzinfo is None
                    or published_before.utcoffset() is None
                    or published_before > now
                )
            )
            or type(batch_size) is not int
            or not 1 <= batch_size <= _MAX_RECONCILIATION_BATCH
        ):
            raise ValueError("Transcript work reconciliation parameters are invalid.")

        indexing_rows = await self._indexing_candidates(
            now=now, batch_size=batch_size, published_before=published_before
        )
        cleanup_rows = await self._cleanup_candidates(
            now=now, batch_size=batch_size, published_before=published_before
        )
        # Each indexed query is independently bounded. Merge by age so neither
        # lifecycle can starve when both have work; mutate no more than batch_size.
        candidates = [
            ("index", job, event) for job, event in indexing_rows
        ] + [
            ("cleanup", job, event) for job, event in cleanup_rows
        ]
        candidates.sort(key=lambda item: (item[1].created_at, str(item[1].job_id)))

        indexing_requeued = cleanup_requeued = repaired = terminalized = 0
        for kind, job, event in candidates[:batch_size]:
            if job.attempt_count >= job.max_attempts:
                self._terminalize_exhausted(job, now)
                terminalized += 1
                continue
            if kind == "index":
                repaired_now = await self._ensure_index_event(job, event, now)
                indexing_requeued += 1
            else:
                repaired_now = await self._ensure_cleanup_event(job, event, now)
                cleanup_requeued += 1
            repaired += int(repaired_now)

        await self._session.flush()
        return TranscriptWorkReconciliationResult(
            examined=min(len(candidates), batch_size),
            indexing_requeued=indexing_requeued,
            cleanup_requeued=cleanup_requeued,
            outbox_events_repaired=repaired,
            terminalized=terminalized,
        )

    async def _indexing_candidates(
        self, *, now: datetime, batch_size: int, published_before: datetime | None
    ) -> list[tuple[TranscriptIndexJobRecord, JobOutboxEvent | None]]:
        job = TranscriptIndexJobRecord
        event = JobOutboxEvent
        latest_revision = (
            select(func.max(Transcript.revision_number))
            .where(Transcript.meeting_id == job.meeting_id)
            .correlate_except(Transcript)
            .scalar_subquery()
        )
        retry_due = and_(
            job.status == "pending",
            job.next_attempt_at.is_not(None),
            job.next_attempt_at <= now,
        )
        expired_lease = and_(
            job.status == "running",
            job.lease_expires_at.is_not(None),
            job.lease_expires_at <= now,
        )
        stale_unclaimed = and_(
            published_before is not None,
            job.status == "pending",
            job.last_attempt_at.is_(None),
            job.next_attempt_at.is_(None),
            event.published_at <= published_before,
        ) if published_before is not None else false()
        needs_republication = or_(
            event.id.is_(None),
            and_(event.status == "published", or_(retry_due, expired_lease, stale_unclaimed)),
        )
        statement = (
            select(job, event)
            .join(Meeting, Meeting.id == job.meeting_id)
            .join(
                Transcript,
                and_(Transcript.id == job.transcript_id, Transcript.meeting_id == job.meeting_id),
            )
            .outerjoin(event, event.transcript_index_job_id == job.job_id)
            .where(
                Meeting.created_by == job.owner_id,
                Meeting.deleted_at.is_(None),
                Transcript.revision_number == latest_revision,
                job.embedding_generation == TRANSCRIPT_INDEX_GENERATION,
                or_(
                    retry_due,
                    expired_lease,
                    and_(job.status == "pending", job.next_attempt_at.is_(None)),
                ),
                needs_republication,
            )
            .order_by(job.created_at.asc(), job.job_id.asc())
            .limit(batch_size)
            .with_for_update(of=job, skip_locked=True)
        )
        rows = (await self._session.execute(statement)).all()
        return [(row[0], row[1]) for row in rows]

    async def _cleanup_candidates(
        self, *, now: datetime, batch_size: int, published_before: datetime | None
    ) -> list[tuple[TranscriptIndexCleanupJobRecord, JobOutboxEvent | None]]:
        job = TranscriptIndexCleanupJobRecord
        event = JobOutboxEvent
        latest_revision = (
            select(func.max(Transcript.revision_number))
            .where(Transcript.meeting_id == job.meeting_id)
            .correlate_except(Transcript)
            .scalar_subquery()
        )
        retry_due = and_(
            job.status == "pending",
            job.next_attempt_at.is_not(None),
            job.next_attempt_at <= now,
        )
        expired_lease = and_(
            job.status == "running",
            job.lease_expires_at.is_not(None),
            job.lease_expires_at <= now,
        )
        stale_unclaimed = and_(
            published_before is not None,
            job.status == "pending",
            job.last_attempt_at.is_(None),
            job.next_attempt_at.is_(None),
            event.published_at <= published_before,
        ) if published_before is not None else false()
        meeting_deletion_is_current = and_(
            job.reason == TranscriptIndexCleanupReason.MEETING_DELETED.value,
            Meeting.deleted_at.is_not(None),
            job.transcript_id.is_(None),
        )
        revision_cleanup_is_current = and_(
            job.reason == TranscriptIndexCleanupReason.REVISION_SUPERSEDED.value,
            job.transcript_id.is_not(None),
            Transcript.id == job.transcript_id,
            Transcript.meeting_id == job.meeting_id,
            Transcript.revision_number < latest_revision,
        )
        statement = (
            select(job, event)
            .join(Meeting, Meeting.id == job.meeting_id)
            .outerjoin(Transcript, Transcript.id == job.transcript_id)
            .outerjoin(event, event.cleanup_job_id == job.job_id)
            .where(
                Meeting.created_by == job.owner_id,
                job.cleanup_generation == TRANSCRIPT_CLEANUP_GENERATION,
                job.schema_version == 1,
                or_(meeting_deletion_is_current, revision_cleanup_is_current),
                or_(
                    retry_due,
                    expired_lease,
                    and_(job.status == "pending", job.next_attempt_at.is_(None)),
                ),
                or_(
                    event.id.is_(None),
                    and_(
                        event.status == "published",
                        or_(retry_due, expired_lease, stale_unclaimed),
                    ),
                ),
            )
            .order_by(job.created_at.asc(), job.job_id.asc())
            .limit(batch_size)
            .with_for_update(of=job, skip_locked=True)
        )
        rows = (await self._session.execute(statement)).all()
        return [(row[0], row[1]) for row in rows]

    async def _ensure_index_event(
        self,
        job: TranscriptIndexJobRecord,
        event: JobOutboxEvent | None,
        now: datetime,
    ) -> bool:
        event_id = transcript_indexing_event_id(job.job_id)
        envelope = TranscriptIndexingJobEnvelope(
            event_id=event_id,
            job_id=job.job_id,
            meeting_id=job.meeting_id,
            transcript_id=job.transcript_id,
            embedding_generation=job.embedding_generation,
        )
        if event is None:
            await self._session.execute(
                insert(JobOutboxEvent)
                .values(
                    id=event_id,
                    job_id=job.job_id,
                    processing_job_id=None,
                    transcript_index_job_id=job.job_id,
                    cleanup_job_id=None,
                    owner_id=job.owner_id,
                    event_type=TRANSCRIPT_INDEXING_EVENT_TYPE,
                    payload=envelope.model_dump(mode="json"),
                    status="pending",
                    attempt_count=0,
                    ambiguity_recovery_count=0,
                    available_at=now,
                )
                .on_conflict_do_nothing(index_elements=[JobOutboxEvent.job_id])
            )
            persisted = await self._session.scalar(
                select(JobOutboxEvent).where(JobOutboxEvent.job_id == job.job_id)
            )
            self._validate_event_identity(
                persisted,
                expected_id=event_id,
                job_id=job.job_id,
                owner_id=job.owner_id,
                event_type=TRANSCRIPT_INDEXING_EVENT_TYPE,
                cleanup=False,
                payload=envelope.model_dump(mode="json"),
            )
            return True
        self._validate_event_identity(
            event,
            expected_id=event_id,
            job_id=job.job_id,
            owner_id=job.owner_id,
            event_type=TRANSCRIPT_INDEXING_EVENT_TYPE,
            cleanup=False,
            payload=envelope.model_dump(mode="json"),
        )
        self._reopen_published_event(event, now)
        return False

    async def _ensure_cleanup_event(
        self,
        job: TranscriptIndexCleanupJobRecord,
        event: JobOutboxEvent | None,
        now: datetime,
    ) -> bool:
        if job.reason == TranscriptIndexCleanupReason.MEETING_DELETED.value:
            envelope = TranscriptIndexCleanupEnvelope.for_meeting(
                owner_id=job.owner_id,
                meeting_id=job.meeting_id,
                cleanup_generation=job.cleanup_generation,
            )
        else:
            envelope = TranscriptIndexCleanupEnvelope.for_revision(
                owner_id=job.owner_id,
                meeting_id=job.meeting_id,
                transcript_id=job.transcript_id,
                cleanup_generation=job.cleanup_generation,
            )
        if envelope.job_id != job.job_id or envelope.schema_version != job.schema_version:
            raise ValueError("Persisted cleanup identity is not reproducible.")
        if event is None:
            await self._session.execute(
                insert(JobOutboxEvent)
                .values(
                    id=envelope.event_id,
                    job_id=job.job_id,
                    processing_job_id=None,
                    transcript_index_job_id=None,
                    cleanup_job_id=job.job_id,
                    owner_id=job.owner_id,
                    event_type=TRANSCRIPT_CLEANUP_EVENT_TYPE,
                    payload=envelope.model_dump(mode="json"),
                    status="pending",
                    attempt_count=0,
                    ambiguity_recovery_count=0,
                    available_at=now,
                )
                .on_conflict_do_nothing(index_elements=[JobOutboxEvent.job_id])
            )
            persisted = await self._session.scalar(
                select(JobOutboxEvent).where(JobOutboxEvent.job_id == job.job_id)
            )
            self._validate_event_identity(
                persisted,
                expected_id=envelope.event_id,
                job_id=job.job_id,
                owner_id=job.owner_id,
                event_type=TRANSCRIPT_CLEANUP_EVENT_TYPE,
                cleanup=True,
                payload=envelope.model_dump(mode="json"),
            )
            return True
        self._validate_event_identity(
            event,
            expected_id=envelope.event_id,
            job_id=job.job_id,
            owner_id=job.owner_id,
            event_type=TRANSCRIPT_CLEANUP_EVENT_TYPE,
            cleanup=True,
            payload=envelope.model_dump(mode="json"),
        )
        self._reopen_published_event(event, now)
        return False

    @staticmethod
    def _validate_event_identity(
        event: JobOutboxEvent | None,
        *,
        expected_id: UUID,
        job_id: UUID,
        owner_id: UUID,
        event_type: str,
        cleanup: bool,
        payload: dict[str, Any],
    ) -> None:
        typed_references_match = (
            event is not None
            and event.processing_job_id is None
            and (
                event.cleanup_job_id == job_id
                and event.transcript_index_job_id is None
                if cleanup
                else event.cleanup_job_id is None
                and event.transcript_index_job_id == job_id
            )
        )
        if event is None or (
            event.id != expected_id
            or event.job_id != job_id
            or event.owner_id != owner_id
            or event.event_type != event_type
            or event.payload != payload
            or not typed_references_match
        ):
            raise ValueError("Persisted transcript work outbox identity is inconsistent.")

    @staticmethod
    def _reopen_published_event(event: JobOutboxEvent, now: datetime) -> None:
        if event.status != "published":
            raise ValueError("Only a published transcript work event can be reconciled.")
        event.status = "pending"
        event.published_at = None
        event.available_at = now
        event.lock_token = None
        event.locked_until = None
        event.last_error_category = None
        event.last_error_message = None

    @staticmethod
    def _terminalize_exhausted(job: Any, now: datetime) -> None:
        job.status = "failed"
        job.failure_category = "attempts_exhausted"
        job.failure_message = "Transcript work attempts are exhausted."
        job.completed_at = now
        job.next_attempt_at = None
        job.lease_token = None
        job.lease_expires_at = None


__all__ = [
    "TranscriptWorkReconciliationRepository",
    "TranscriptWorkReconciliationResult",
]
