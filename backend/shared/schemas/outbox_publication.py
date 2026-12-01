"""Strict request and acknowledgment contracts for outbox publication."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from shared.schemas.strict_types import CanonicalUUID
from pydantic import BaseModel, ConfigDict, model_validator

from shared.schemas.ai_job_envelope import AIProcessingJobEnvelope
from shared.schemas.transcript_indexing_job import (
    TRANSCRIPT_INDEXING_EVENT_TYPE,
    TranscriptIndexingJobEnvelope,
)
from shared.schemas.transcript_index_cleanup_job import (
    TRANSCRIPT_CLEANUP_EVENT_TYPE,
    TranscriptIndexCleanupEnvelope,
)


class OutboxPublicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    event_id: CanonicalUUID
    owner_id: CanonicalUUID
    job_id: CanonicalUUID
    event_type: Literal["ai.processing.requested.v1"]
    payload: AIProcessingJobEnvelope

    @model_validator(mode="after")
    def validate_job_identity(self) -> OutboxPublicationRequest:
        if self.payload.job_id != self.job_id:
            raise ValueError("Outbox job identity does not match the envelope.")
        return self


class OutboxPublicationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: CanonicalUUID
    job_id: CanonicalUUID


class TranscriptIndexOutboxPublicationRequest(BaseModel):
    """Authenticated Meeting Service request to publish one typed index job."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    event_id: CanonicalUUID
    owner_id: CanonicalUUID
    job_id: CanonicalUUID
    event_type: Literal["transcript.indexing.requested.v1"]
    payload: TranscriptIndexingJobEnvelope

    @model_validator(mode="after")
    def validate_identity(self) -> TranscriptIndexOutboxPublicationRequest:
        if (
            self.event_type != TRANSCRIPT_INDEXING_EVENT_TYPE
            or self.payload.event_id != self.event_id
            or self.payload.job_id != self.job_id
        ):
            raise ValueError("Transcript indexing outbox identity is inconsistent.")
        return self


class TranscriptCleanupOutboxPublicationRequest(BaseModel):
    """Meeting-authenticated request for one persisted cleanup event."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    event_id: CanonicalUUID
    owner_id: CanonicalUUID
    job_id: CanonicalUUID
    event_type: Literal["transcript.index.cleanup.requested.v1"]
    payload: TranscriptIndexCleanupEnvelope

    @model_validator(mode="after")
    def validate_identity(self) -> TranscriptCleanupOutboxPublicationRequest:
        if (
            self.event_type != TRANSCRIPT_CLEANUP_EVENT_TYPE
            or self.payload.event_id != self.event_id
            or self.payload.job_id != self.job_id
        ):
            raise ValueError("Transcript cleanup outbox identity is inconsistent.")
        return self


class AuthorizedTranscriptIndexingJobMessage(BaseModel):
    """Queue message containing a public envelope and its AI-signed authority."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    envelope: TranscriptIndexingJobEnvelope
    authorization: str


class AuthorizedTranscriptIndexCleanupJobMessage(BaseModel):
    """Queue envelope and AI-signed authorization, without transcript data."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    envelope: TranscriptIndexCleanupEnvelope
    authorization: str


__all__ = [
    "OutboxPublicationRequest",
    "OutboxPublicationResponse",
    "TranscriptIndexOutboxPublicationRequest",
    "TranscriptCleanupOutboxPublicationRequest",
    "AuthorizedTranscriptIndexingJobMessage",
    "AuthorizedTranscriptIndexCleanupJobMessage",
]
