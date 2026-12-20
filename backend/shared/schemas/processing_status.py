"""Client-safe view of the latest persisted processing job for a meeting."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from shared.jobs.lifecycle import JobStatus


class MeetingProcessingStatus(BaseModel):
    meeting_id: UUID
    status: JobStatus | None = None
    recovery_job_id: UUID | None = None
    operation_statuses: dict[str, str] | None = None
    failed_operations: list[str] | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    indexing_status: Literal["pending", "running", "completed", "failed", "superseded"] | None = None
    indexing_updated_at: datetime | None = None
    indexing_completed_at: datetime | None = None
