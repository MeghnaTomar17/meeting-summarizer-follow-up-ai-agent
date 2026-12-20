"""
Purpose: Meeting aggregate schema.
Future responsibilities: CRUD, lifecycle status, participant links.
Service ownership: Shared (meeting-service, gateway-service).
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError

from shared.jobs.lifecycle import JobStatus
from shared.utils.participants import normalize_participant_names
from shared.utils.timezones import validate_timezone_name


class MeetingStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class MeetingBase(BaseModel):
    title: str
    description: str | None = None
    scheduled_at: datetime | None = None
    timezone_name: str | None = Field(default=None, max_length=128)
    participants: list[str] = Field(default_factory=list)

    @field_validator("timezone_name")
    @classmethod
    def validate_timezone_name(cls, value: str | None) -> str | None:
        return validate_timezone_name(value)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_occurrence(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Meeting date and time must include a UTC offset.")
    try:
        instant = value.astimezone(timezone.utc)
    except OverflowError:
        raise ValueError("Meeting date and time is outside the supported UTC range.") from None
    if instant > _utc_now():
        raise PydanticCustomError("future_meeting", "Meeting date and time cannot be in the future.")
    return value


# Apply only to writes. Existing records must remain readable.
Occurrence = Annotated[datetime, AfterValidator(_validate_occurrence)]


class MeetingCreate(MeetingBase):
    scheduled_at: Occurrence | None = None
    organization_id: str
    created_by: str


class MeetingCreateRequest(MeetingBase):
    """External meeting input; ownership is derived from the authenticated user."""

    model_config = ConfigDict(extra="forbid")

    organization_id: str
    scheduled_at: Occurrence | None = None

    @field_validator("participants")
    @classmethod
    def normalize_participants(cls, value: list[str]) -> list[str]:
        return normalize_participant_names(value)


class MeetingUpdate(BaseModel):
    """Partial update payload for mutable meeting details."""

    title: str = Field(default_factory=str)
    description: str | None = None
    scheduled_at: Occurrence | None = None
    timezone_name: str | None = Field(default=None, max_length=128)
    participants: list[str] = Field(default_factory=list)

    @field_validator("timezone_name")
    @classmethod
    def validate_timezone_name(cls, value: str | None) -> str | None:
        return validate_timezone_name(value)

    @field_validator("participants")
    @classmethod
    def normalize_participants(cls, value: list[str]) -> list[str]:
        return normalize_participant_names(value)


class MeetingStatusUpdate(BaseModel):
    """Legacy manual status input for meetings without a processing job."""

    model_config = ConfigDict(extra="forbid")

    status: MeetingStatus


class MeetingInDB(MeetingBase):
    id: str
    organization_id: str
    created_by: str
    status: MeetingStatus = MeetingStatus.PENDING
    created_at: datetime
    updated_at: datetime

    # TODO: recording_url, duration_seconds, source (upload|calendar|zoom)


class MeetingPublic(MeetingBase):
    """Client-safe meeting representation — excludes internal ownership fields."""

    id: str
    status: MeetingStatus = MeetingStatus.PENDING
    created_at: datetime
    updated_at: datetime


class MeetingCollectionItem(MeetingPublic):
    """Meeting list row with the latest durable processing-job status, if any."""

    processing_status: JobStatus | None = None
