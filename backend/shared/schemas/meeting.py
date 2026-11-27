"""
Purpose: Meeting aggregate schema.
Future responsibilities: CRUD, lifecycle status, participant links.
Service ownership: Shared (meeting-service, gateway-service).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from shared.jobs.lifecycle import JobStatus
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


class MeetingCreate(MeetingBase):
    organization_id: str
    created_by: str


class MeetingCreateRequest(MeetingBase):
    """External meeting input; ownership is derived from the authenticated user."""

    model_config = ConfigDict(extra="forbid")

    organization_id: str


class MeetingUpdate(BaseModel):
    """Partial update payload for mutable meeting details."""

    title: str = Field(default_factory=str)
    description: str | None = None
    scheduled_at: datetime | None = None
    timezone_name: str | None = Field(default=None, max_length=128)
    participants: list[str] = Field(default_factory=list)

    @field_validator("timezone_name")
    @classmethod
    def validate_timezone_name(cls, value: str | None) -> str | None:
        return validate_timezone_name(value)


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
