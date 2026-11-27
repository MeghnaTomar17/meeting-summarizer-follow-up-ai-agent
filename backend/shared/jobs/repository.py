"""PostgreSQL repository for durable processing-job lifecycle rows."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models.meeting import Meeting
from shared.database.models.meeting import MeetingStatus
from shared.database.models.processing_job import ProcessingJobRecord
from shared.jobs.status_projection import meeting_status_for_job_status


class ProcessingJobRepository:
    """Data access only; transaction ownership stays in ProcessingJobService."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_if_absent(self, record: ProcessingJobRecord) -> ProcessingJobRecord:
        statement = (
            insert(ProcessingJobRecord)
            .values(**{
                column.name: getattr(record, column.name)
                for column in ProcessingJobRecord.__table__.columns
                if column.name not in {"created_at", "updated_at"}
            })
            .on_conflict_do_nothing(index_elements=[ProcessingJobRecord.job_id])
        )
        await self._session.execute(statement)
        await self._session.flush()
        return await self.get_by_id(record.job_id)

    async def get_by_id(self, job_id: UUID, *, for_update: bool = False) -> ProcessingJobRecord | None:
        statement = select(ProcessingJobRecord).where(ProcessingJobRecord.job_id == job_id)
        if for_update:
            statement = statement.with_for_update()
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def update(self, record: ProcessingJobRecord) -> ProcessingJobRecord:
        await self._session.flush()
        return record

    async def synchronize_meeting_status_from_latest_job(
        self, meeting_id: UUID, owner_id: UUID
    ) -> MeetingStatus:
        """Project the latest owner-authorized job status onto its Meeting row.

        The caller owns the transaction. Locking the Meeting row serializes
        projections made by concurrent job lifecycle transactions.
        """
        meeting_result = await self._session.execute(
            select(Meeting)
            .where(
                Meeting.id == meeting_id,
                Meeting.created_by == owner_id,
            )
            .with_for_update()
        )
        meeting = meeting_result.scalar_one_or_none()
        if meeting is None:
            raise ValueError("Processing job meeting is unavailable to its owner.")

        latest_status = await self._session.scalar(
            select(ProcessingJobRecord.status)
            .where(
                ProcessingJobRecord.meeting_id == meeting_id,
                ProcessingJobRecord.owner_id == owner_id,
            )
            .order_by(
                ProcessingJobRecord.created_at.desc(),
                ProcessingJobRecord.job_id.desc(),
            )
            .limit(1)
        )
        if latest_status is None:
            raise ValueError("Processing job status is unavailable for its meeting.")
        meeting.status = meeting_status_for_job_status(latest_status)
        await self._session.flush()
        return meeting.status
