"""Transactional cleanup-job registration and fenced execution state."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models.job_outbox_event import JobOutboxEvent
from shared.database.models.meeting import Meeting
from shared.database.models.transcript import Transcript
from shared.database.models.transcript_index_cleanup_job import TranscriptIndexCleanupJobRecord
from shared.schemas.transcript_index_cleanup_job import (
    TRANSCRIPT_CLEANUP_EVENT_TYPE,
    TranscriptIndexCleanupEnvelope,
    TranscriptIndexCleanupReason,
)
from shared.jobs.outbox_policy import outbox_retry_delay


_CLEANUP_MAX_ATTEMPTS = 3
_CLEANUP_RETRY_BASE_SECONDS = 2
_CLEANUP_RETRY_CAP_SECONDS = 60


@dataclass(frozen=True)
class TranscriptIndexCleanupClaim:
    record: TranscriptIndexCleanupJobRecord
    envelope: TranscriptIndexCleanupEnvelope
    lease_token: UUID


@dataclass(frozen=True)
class TranscriptIndexCleanupDeferred:
    retry_after_seconds: float


class TranscriptIndexCleanupIdentityError(ValueError):
    """Cleanup event and persisted owner/source identity disagree."""


class TranscriptIndexCleanupJobRepository:
    """Persist cleanup intent; transaction ownership remains with the caller."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def resolve_publication_identity(
        self,
        *,
        event_id: UUID,
        job_id: UUID,
        lease_token: UUID,
        now: datetime,
    ) -> tuple[UUID, TranscriptIndexCleanupEnvelope]:
        """Resolve owner and scope from a current persisted cleanup claim."""
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Transcript cleanup publication time must be timezone-aware.")
        event = await self._session.scalar(
            select(JobOutboxEvent).where(
                JobOutboxEvent.id == event_id,
                JobOutboxEvent.job_id == job_id,
                JobOutboxEvent.cleanup_job_id == job_id,
                JobOutboxEvent.event_type == TRANSCRIPT_CLEANUP_EVENT_TYPE,
                JobOutboxEvent.status == "pending",
                JobOutboxEvent.lock_token == lease_token,
                JobOutboxEvent.locked_until > now,
            )
        )
        try:
            if event is None:
                raise ValueError
            envelope = TranscriptIndexCleanupEnvelope.model_validate_json(
                json.dumps(event.payload, allow_nan=False, separators=(",", ":"))
            )
        except Exception:
            raise TranscriptIndexCleanupIdentityError(
                "Transcript cleanup publication identity is invalid."
            ) from None
        record = await self._session.scalar(
            select(TranscriptIndexCleanupJobRecord).where(
                TranscriptIndexCleanupJobRecord.job_id == job_id
            )
        )
        if (
            event is None
            or record is None
            or envelope.event_id != event_id
            or envelope.job_id != job_id
            or event.owner_id != record.owner_id
            or record.meeting_id != envelope.meeting_id
            or record.transcript_id != envelope.transcript_id
            or record.reason != envelope.reason.value
            or record.cleanup_generation != envelope.cleanup_generation
            or record.schema_version != envelope.schema_version
            or record.status in {"completed", "failed"}
        ):
            raise TranscriptIndexCleanupIdentityError(
                "Transcript cleanup publication is not eligible."
            )
        meeting = await self._session.scalar(
            select(Meeting).where(Meeting.id == record.meeting_id)
        )
        if meeting is None or meeting.created_by != record.owner_id:
            raise TranscriptIndexCleanupIdentityError(
                "Transcript cleanup owner is not the persisted meeting owner."
            )
        if record.reason == TranscriptIndexCleanupReason.MEETING_DELETED.value:
            if meeting.deleted_at is None:
                raise TranscriptIndexCleanupIdentityError(
                    "Meeting cleanup requires a persisted deletion tombstone."
                )
        else:
            source = await self._session.scalar(
                select(Transcript).where(
                    Transcript.id == record.transcript_id,
                    Transcript.meeting_id == record.meeting_id,
                )
            )
            latest = await self._session.scalar(
                select(func.max(Transcript.revision_number)).where(
                    Transcript.meeting_id == record.meeting_id
                )
            )
            if source is None or source.revision_number >= (latest or 0):
                raise TranscriptIndexCleanupIdentityError(
                    "Revision cleanup requires a persisted superseded source."
                )
        return record.owner_id, envelope

    async def register_meeting_deleted(
        self,
        *,
        owner_id: UUID,
        meeting_id: UUID,
        cleanup_generation: str,
    ) -> TranscriptIndexCleanupJobRecord:
        meeting = await self._session.scalar(
            select(Meeting).where(Meeting.id == meeting_id).with_for_update()
        )
        if (
            meeting is None
            or meeting.created_by != owner_id
            or meeting.deleted_at is None
        ):
            raise TranscriptIndexCleanupIdentityError(
                "Meeting cleanup source is not an authorized tombstone."
            )
        envelope = TranscriptIndexCleanupEnvelope.for_meeting(
            owner_id=owner_id,
            meeting_id=meeting_id,
            cleanup_generation=cleanup_generation,
        )
        return await self._register(meeting=meeting, owner_id=owner_id, envelope=envelope)

    async def register_revision_superseded(
        self,
        *,
        owner_id: UUID,
        meeting_id: UUID,
        transcript_id: UUID,
        cleanup_generation: str,
    ) -> TranscriptIndexCleanupJobRecord:
        meeting = await self._session.scalar(
            select(Meeting).where(Meeting.id == meeting_id).with_for_update()
        )
        transcript = await self._session.scalar(
            select(Transcript).where(
                Transcript.id == transcript_id,
                Transcript.meeting_id == meeting_id,
            )
        )
        latest_revision = await self._session.scalar(
            select(func.max(Transcript.revision_number)).where(
                Transcript.meeting_id == meeting_id
            )
        )
        if (
            meeting is None
            or meeting.created_by != owner_id
            or transcript is None
            or transcript.revision_number >= (latest_revision or 0)
        ):
            raise TranscriptIndexCleanupIdentityError(
                "Transcript cleanup source is not an authorized superseded revision."
            )
        envelope = TranscriptIndexCleanupEnvelope.for_revision(
            owner_id=owner_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            cleanup_generation=cleanup_generation,
        )
        return await self._register(meeting=meeting, owner_id=owner_id, envelope=envelope)

    async def _register(
        self,
        *,
        meeting: Meeting,
        owner_id: UUID,
        envelope: TranscriptIndexCleanupEnvelope,
    ) -> TranscriptIndexCleanupJobRecord:
        values = {
            "job_id": envelope.job_id,
            "meeting_id": meeting.id,
            "transcript_id": envelope.transcript_id,
            "owner_id": owner_id,
            "reason": envelope.reason.value,
            "cleanup_generation": envelope.cleanup_generation,
            "schema_version": envelope.schema_version,
            "status": "pending",
            "attempt_count": 0,
            "max_attempts": _CLEANUP_MAX_ATTEMPTS,
        }
        await self._session.execute(
            insert(TranscriptIndexCleanupJobRecord)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[TranscriptIndexCleanupJobRecord.job_id])
        )
        record = await self._session.scalar(
            select(TranscriptIndexCleanupJobRecord)
            .where(TranscriptIndexCleanupJobRecord.job_id == envelope.job_id)
            .with_for_update()
        )
        if record is None or any(
            getattr(record, key) != value for key, value in values.items()
            if key not in {"status", "attempt_count", "max_attempts"}
        ):
            raise TranscriptIndexCleanupIdentityError(
                "Cleanup job identity conflicts with persisted source data."
            )
        await self._session.execute(
            insert(JobOutboxEvent)
            .values(
                id=envelope.event_id,
                job_id=envelope.job_id,
                processing_job_id=None,
                transcript_index_job_id=None,
                cleanup_job_id=envelope.job_id,
                owner_id=owner_id,
                event_type=TRANSCRIPT_CLEANUP_EVENT_TYPE,
                payload=envelope.model_dump(mode="json"),
                status="pending",
                attempt_count=0,
                ambiguity_recovery_count=0,
            )
            .on_conflict_do_nothing(index_elements=[JobOutboxEvent.job_id])
        )
        event = await self._session.scalar(
            select(JobOutboxEvent).where(JobOutboxEvent.job_id == envelope.job_id)
        )
        if (
            event is None
            or event.id != envelope.event_id
            or event.cleanup_job_id != envelope.job_id
            or event.owner_id != owner_id
            or event.event_type != TRANSCRIPT_CLEANUP_EVENT_TYPE
            or event.payload != envelope.model_dump(mode="json")
        ):
            raise TranscriptIndexCleanupIdentityError(
                "Cleanup outbox identity conflicts with persisted source data."
            )
        return record

    async def claim(
        self,
        *,
        envelope: TranscriptIndexCleanupEnvelope,
        owner_id: UUID,
        now: datetime,
        lease_token: UUID,
        lease_seconds: int = 900,
    ) -> TranscriptIndexCleanupClaim | TranscriptIndexCleanupDeferred | None:
        if (
            now.tzinfo is None or now.utcoffset() is None
            or type(lease_seconds) is not int or not 1 <= lease_seconds <= 1800
        ):
            raise ValueError("Transcript cleanup lease parameters are invalid.")
        record = await self._session.scalar(
            select(TranscriptIndexCleanupJobRecord)
            .where(TranscriptIndexCleanupJobRecord.job_id == envelope.job_id)
            .with_for_update()
        )
        event = await self._session.scalar(
            select(JobOutboxEvent).where(
                JobOutboxEvent.id == envelope.event_id,
                JobOutboxEvent.job_id == envelope.job_id,
                JobOutboxEvent.cleanup_job_id == envelope.job_id,
                JobOutboxEvent.owner_id == owner_id,
                JobOutboxEvent.event_type == TRANSCRIPT_CLEANUP_EVENT_TYPE,
            )
        )
        if (
            record is None or event is None
            or record.owner_id != owner_id
            or record.meeting_id != envelope.meeting_id
            or record.transcript_id != envelope.transcript_id
            or record.reason != envelope.reason.value
            or record.cleanup_generation != envelope.cleanup_generation
            or record.schema_version != envelope.schema_version
            or event.payload != envelope.model_dump(mode="json")
        ):
            raise TranscriptIndexCleanupIdentityError(
                "Transcript cleanup identity is not registered."
            )
        if event.status != "published":
            return TranscriptIndexCleanupDeferred(retry_after_seconds=2.0)
        meeting = await self._session.scalar(
            select(Meeting).where(Meeting.id == record.meeting_id)
        )
        if meeting is None or meeting.created_by != owner_id:
            raise TranscriptIndexCleanupIdentityError(
                "Transcript cleanup owner is not the persisted meeting owner."
            )
        if record.reason == TranscriptIndexCleanupReason.MEETING_DELETED.value:
            if meeting.deleted_at is None:
                raise TranscriptIndexCleanupIdentityError(
                    "Meeting cleanup requires a persisted deletion tombstone."
                )
        else:
            source = await self._session.scalar(
                select(Transcript).where(
                    Transcript.id == record.transcript_id,
                    Transcript.meeting_id == record.meeting_id,
                )
            )
            latest = await self._session.scalar(
                select(func.max(Transcript.revision_number)).where(
                    Transcript.meeting_id == record.meeting_id
                )
            )
            if source is None or source.revision_number >= (latest or 0):
                raise TranscriptIndexCleanupIdentityError(
                    "Revision cleanup requires a superseded transcript revision."
                )
        if record.status in {"completed", "failed"}:
            return None
        if record.next_attempt_at is not None and record.next_attempt_at > now:
            return TranscriptIndexCleanupDeferred(
                retry_after_seconds=min(60.0, (record.next_attempt_at - now).total_seconds())
            )
        if (
            record.status == "running"
            and record.lease_expires_at is not None
            and record.lease_expires_at > now
        ):
            return TranscriptIndexCleanupDeferred(
                retry_after_seconds=min(60.0, (record.lease_expires_at - now).total_seconds())
            )
        if record.attempt_count >= record.max_attempts:
            record.status = "failed"
            record.failure_category = "attempts_exhausted"
            record.failure_message = "Transcript cleanup attempts are exhausted."
            record.completed_at = now
            record.next_attempt_at = None
            record.lease_token = None
            record.lease_expires_at = None
            await self._session.flush()
            return None
        record.status = "running"
        record.attempt_count += 1
        record.started_at = record.started_at or now
        record.last_attempt_at = now
        record.completed_at = None
        record.next_attempt_at = None
        record.lease_token = lease_token
        record.lease_expires_at = now + timedelta(seconds=lease_seconds)
        await self._session.flush()
        return TranscriptIndexCleanupClaim(record, envelope, lease_token)

    async def complete(
        self, *, job_id: UUID, lease_token: UUID, completed_at: datetime
    ) -> bool:
        record = await self._live_lease(job_id, lease_token, completed_at)
        if record is None:
            return False
        record.status = "completed"
        record.completed_at = completed_at
        record.failure_category = None
        record.failure_message = None
        record.next_attempt_at = None
        record.lease_token = None
        record.lease_expires_at = None
        await self._session.flush()
        return True

    async def fail(
        self,
        *,
        job_id: UUID,
        lease_token: UUID,
        failed_at: datetime,
        category: str,
        retryable: bool,
    ) -> bool:
        if category not in {"search_unavailable", "cleanup_invalid", "attempts_exhausted"}:
            raise ValueError("Transcript cleanup failure category is invalid.")
        record = await self._live_lease(job_id, lease_token, failed_at)
        if record is None:
            return False
        record.failure_category = category
        record.failure_message = "Transcript vector cleanup could not be completed."
        record.lease_token = None
        record.lease_expires_at = None
        if retryable and record.attempt_count < record.max_attempts:
            record.status = "pending"
            record.completed_at = None
            record.next_attempt_at = failed_at + timedelta(
                seconds=outbox_retry_delay(
                    record.attempt_count,
                    base_seconds=_CLEANUP_RETRY_BASE_SECONDS,
                    maximum_seconds=_CLEANUP_RETRY_CAP_SECONDS,
                )
            )
        else:
            record.status = "failed"
            record.completed_at = failed_at
            record.next_attempt_at = None
        await self._session.flush()
        return True

    async def _live_lease(
        self, job_id: UUID, lease_token: UUID, now: datetime
    ) -> TranscriptIndexCleanupJobRecord | None:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Transcript cleanup lifecycle time must be timezone-aware.")
        return await self._session.scalar(
            select(TranscriptIndexCleanupJobRecord)
            .where(
                TranscriptIndexCleanupJobRecord.job_id == job_id,
                TranscriptIndexCleanupJobRecord.status == "running",
                TranscriptIndexCleanupJobRecord.lease_token == lease_token,
                TranscriptIndexCleanupJobRecord.lease_expires_at > now,
            )
            .with_for_update()
        )


__all__ = [
    "TranscriptIndexCleanupClaim",
    "TranscriptIndexCleanupDeferred",
    "TranscriptIndexCleanupIdentityError",
    "TranscriptIndexCleanupJobRepository",
]
