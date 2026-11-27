"""Trusted transcript source and compact indexing result contracts."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from shared.schemas.transcript import TranscriptInDB
from shared.schemas.transcript_indexing_job import TranscriptIndexingJobEnvelope


class TranscriptIndexSource(BaseModel):
    """Persisted transcript plus authoritative meeting organization metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    transcript: TranscriptInDB
    organization_id: UUID


class TranscriptIndexingResult(BaseModel):
    """Safe summary of a completed transcript-index replacement."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    meeting_id: UUID
    transcript_id: UUID
    status: Literal["indexed", "empty"]
    chunk_count: int = Field(ge=0)


class TranscriptIndexingEligibilityRequest(BaseModel):
    """Exact job identity for a current-source recheck; no owner assertion."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    envelope: TranscriptIndexingJobEnvelope


class TranscriptIndexingEligibilityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    is_current: bool


class TranscriptIndexingExecutionRequest(BaseModel):
    """Worker request; authority is the AI-signed envelope in HTTP auth."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    envelope: TranscriptIndexingJobEnvelope
    source: TranscriptIndexSource

    @field_validator("source")
    @classmethod
    def source_matches_envelope(
        cls, source: TranscriptIndexSource, info
    ) -> TranscriptIndexSource:
        envelope = info.data.get("envelope")
        if envelope is not None:
            try:
                if (
                    UUID(source.transcript.meeting_id) != envelope.meeting_id
                    or UUID(source.transcript.id) != envelope.transcript_id
                ):
                    raise ValueError
            except (TypeError, ValueError):
                raise ValueError("Transcript index source identity does not match its envelope.") from None
        return source


class TranscriptSourceReference(BaseModel):
    """Meeting/transcript identity used for bounded current-source checks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    meeting_id: UUID
    transcript_id: UUID


class TranscriptSourceValidationRequest(BaseModel):
    """Bounded candidate vector sources; owner identity is never caller supplied."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    references: list[TranscriptSourceReference] = Field(min_length=1, max_length=50)

    @field_validator("references")
    @classmethod
    def require_unique_references(
        cls, references: list[TranscriptSourceReference]
    ) -> list[TranscriptSourceReference]:
        identities = [(item.meeting_id, item.transcript_id) for item in references]
        if len(identities) != len(set(identities)):
            raise ValueError("Transcript source references must be unique.")
        return references


class TranscriptSourceValidationResponse(BaseModel):
    """Only references current for the verified owner are returned."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    current: list[TranscriptSourceReference] = Field(max_length=50)
