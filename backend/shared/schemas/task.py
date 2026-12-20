"""
Purpose: Action item / task schema extracted from meetings.
Future responsibilities: Assignee, due date, status workflow.
Service ownership: Shared (ai-service, gateway-service).
"""

from __future__ import annotations

from datetime import date as Date, datetime, time as Time
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TaskStatus(str, Enum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class TaskBase(BaseModel):
    meeting_id: str
    title: str
    description: str | None = None
    # Owner-confirmed user identity. Must be an eligible member of the
    # meeting's organization; AI results never populate it.
    assignee_id: str | None = None
    # Unverified transcript-level name proposed by the AI (display-only).
    suggested_assignee_name: str | None = Field(default=None, max_length=200)
    due_at: datetime | None = None


class TaskCreate(BaseModel):
    """Client fields for creating a task under a meeting URL."""

    model_config = ConfigDict(extra="forbid")

    title: str
    description: str | None = None
    assignee_id: str | None = None
    due_at: datetime | None = None


class TaskInDB(TaskBase):
    id: str
    status: TaskStatus = TaskStatus.OPEN
    # Owner-chosen participant of this meeting (a display identity, not a login)
    # and its current name. ``suggested_assignee_name`` stays the AI's suggestion.
    assignee_participant_id: str | None = None
    assignee_participant_name: str | None = None
    # Concurrency token for owner edits and which fields the owner has changed.
    version: int = 1
    owner_edited_fields: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    # TODO: source_segment_index, confidence


class TaskDue(BaseModel):
    """A deadline as the owner states it; the server applies the meeting timezone.

    Without ``at`` the deadline is date-only (stored as the end of that local
    day and presented as a date), never an invented clock time.
    """

    model_config = ConfigDict(extra="forbid")

    day: Date
    at: Time | None = None

    @field_validator("at")
    @classmethod
    def _whole_minutes(cls, value: Time | None) -> Time | None:
        if value is not None and (value.second or value.microsecond or value.tzinfo):
            raise ValueError("Deadline time must be a local time in whole minutes.")
        return value


_CONTENT_FIELDS = (
    "title", "description", "assignee_id", "assignee_participant_id", "due", "due_at",
)


class TaskUpdate(BaseModel):
    """Partial task update; meeting association is immutable.

    Editing content (title, description, either assignee, deadline) must carry
    ``expected_version`` so a stale form cannot overwrite a newer change. A
    status-only change needs no version. ``assignee_participant_id`` and ``due``
    may be sent as ``null`` to clear them.
    """

    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    description: str | None = None
    assignee_id: str | None = None
    assignee_participant_id: str | None = None
    due_at: datetime | None = None
    due: TaskDue | None = None
    status: TaskStatus | None = None
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value or len(value) > 300:
            raise ValueError("Task title must be 1 to 300 characters.")
        return value

    @field_validator("description")
    @classmethod
    def _description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if len(value) > 2000:
            raise ValueError("Task description must be at most 2000 characters.")
        return value or None

    @model_validator(mode="after")
    def reject_null_required_fields(self) -> "TaskUpdate":
        for field_name in ("title", "status"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        if "due" in self.model_fields_set and "due_at" in self.model_fields_set:
            raise ValueError("Send either due or due_at, not both")
        if self.expected_version is None and any(
            name in self.model_fields_set for name in _CONTENT_FIELDS
        ):
            raise ValueError("expected_version is required when editing task fields")
        return self
