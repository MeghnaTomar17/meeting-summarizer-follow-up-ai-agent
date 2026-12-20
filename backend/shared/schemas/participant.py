"""Owner-managed meeting participant API contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from shared.utils.participants import normalize_display_name, normalize_email

IdentityState = Literal["unconfirmed", "confirmed"]
ParticipantSource = Literal["meeting_form", "owner_added"]


class ParticipantCreate(BaseModel):
    """Add a missing participant. An email is optional and never inferred."""

    model_config = ConfigDict(extra="forbid")

    display_name: str
    email: str | None = None
    confirmed: bool = False

    @field_validator("display_name")
    @classmethod
    def _name(cls, value: str) -> str:
        return normalize_display_name(value)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str | None) -> str | None:
        return None if value is None else normalize_email(value)


class ParticipantUpdate(BaseModel):
    """Partial edit guarded by the participant's current version.

    ``email`` may be sent as ``null`` to clear it. Changing or clearing the
    email withdraws any earlier confirmation unless the same request confirms
    again.
    """

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    display_name: str | None = None
    email: str | None = None
    confirmed: bool | None = None

    @field_validator("display_name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else normalize_display_name(value)

    @field_validator("email")
    @classmethod
    def _email(cls, value: str | None) -> str | None:
        return None if value is None else normalize_email(value)


class ParticipantMerge(BaseModel):
    """Fold one participant into another of the same meeting, explicitly."""

    model_config = ConfigDict(extra="forbid")

    into_participant_id: str
    expected_version: int = Field(ge=1)
    target_expected_version: int = Field(ge=1)


class ParticipantPublic(BaseModel):
    id: str
    meeting_id: str
    display_name: str
    original_name: str
    email: str | None = None
    source: ParticipantSource
    identity_state: IdentityState
    confirmed_at: datetime | None = None
    name_corrected_at: datetime | None = None
    aliases: list[str] = Field(default_factory=list)
    version: int
    created_at: datetime
    updated_at: datetime


class ParticipantList(BaseModel):
    items: list[ParticipantPublic]


class ParticipantImpact(BaseModel):
    """What removing or merging a participant would touch."""

    participant_id: str
    assigned_tasks: int


class ParticipantRemoval(BaseModel):
    removed_participant_id: str
    unassigned_tasks: int


class ParticipantMergeResult(BaseModel):
    participant: ParticipantPublic
    merged_participant_id: str
    reassigned_tasks: int


__all__ = [
    "ParticipantCreate",
    "ParticipantImpact",
    "ParticipantList",
    "ParticipantMerge",
    "ParticipantMergeResult",
    "ParticipantPublic",
    "ParticipantRemoval",
    "ParticipantUpdate",
]
