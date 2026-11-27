"""Projection from authoritative processing-job state to Meeting lifecycle."""

from __future__ import annotations

from shared.database.models.meeting import MeetingStatus


_MEETING_STATUS_BY_JOB_STATUS = {
    "queued": MeetingStatus.PENDING,
    "running": MeetingStatus.PROCESSING,
    "completed": MeetingStatus.READY,
    # Partial results contain usable persisted outputs; the exact partial
    # outcome remains visible through the processing-status API.
    "partial": MeetingStatus.READY,
    "failed": MeetingStatus.FAILED,
}


def meeting_status_for_job_status(job_status: str) -> MeetingStatus:
    """Return the coarse Meeting lifecycle state for a durable job status."""
    try:
        return _MEETING_STATUS_BY_JOB_STATUS[job_status]
    except (KeyError, TypeError):
        raise ValueError("Processing job status cannot be projected to a meeting.") from None


__all__ = ["meeting_status_for_job_status"]
