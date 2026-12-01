"""Stable, content-free identities for transcript-index cleanup events."""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID, uuid5

from typing import Annotated, Literal

from shared.schemas.strict_types import CanonicalUUID
from pydantic import BaseModel, ConfigDict, Field, model_validator


TRANSCRIPT_CLEANUP_EVENT_TYPE = "transcript.index.cleanup.requested.v1"
TRANSCRIPT_CLEANUP_PROVIDER = "ollama"
TRANSCRIPT_CLEANUP_MODEL = "qwen3-embedding:0.6b"
TRANSCRIPT_CLEANUP_MODEL_DIGEST = (
    "sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d"
)
TRANSCRIPT_CLEANUP_DIMENSIONS = 1024
TRANSCRIPT_CLEANUP_COLLECTION = "meeting_chunks_qwen3_v1"
TRANSCRIPT_CLEANUP_GENERATION = f"{TRANSCRIPT_CLEANUP_COLLECTION}|cleanup-v1"
_CLEANUP_JOB_NAMESPACE = UUID("2b60c24e-1de9-4b37-9b1c-2fe661c23703")
_CLEANUP_EVENT_NAMESPACE = UUID("d3399616-5be2-4d6f-8c78-e88f093037b9")


class TranscriptIndexCleanupReason(StrEnum):
    MEETING_DELETED = "meeting_deleted"
    REVISION_SUPERSEDED = "revision_superseded"


class TranscriptIndexCleanupEnvelope(BaseModel):
    """Queue identity only; owner authority is looked up from the job row.

    IDs are derived from the trusted owner and source by the constructors. The
    serialized envelope deliberately has no owner ID, transcript content, or
    credentials. Consumers must resolve and authorize the owner from persisted
    state before they act.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    event_id: CanonicalUUID
    job_id: CanonicalUUID
    meeting_id: CanonicalUUID
    transcript_id: CanonicalUUID | None
    # Enum values arrive as JSON strings; allow value lookup in Python mode.
    reason: Annotated[TranscriptIndexCleanupReason, Field(strict=False)]
    cleanup_generation: str = Field(min_length=1, max_length=180)
    schema_version: int = Field(default=1, ge=1, le=1)

    @model_validator(mode="after")
    def validate_scope(self) -> TranscriptIndexCleanupEnvelope:
        if self.cleanup_generation != TRANSCRIPT_CLEANUP_GENERATION:
            raise ValueError("Unsupported transcript cleanup generation.")
        if (
            self.reason is TranscriptIndexCleanupReason.MEETING_DELETED
            and self.transcript_id is not None
        ) or (
            self.reason is TranscriptIndexCleanupReason.REVISION_SUPERSEDED
            and self.transcript_id is None
        ):
            raise ValueError("Cleanup reason and source scope do not match.")
        expected_event_id = uuid5(_CLEANUP_EVENT_NAMESPACE, str(self.job_id))
        if self.event_id != expected_event_id:
            raise ValueError("Cleanup event identity is invalid.")
        return self

    @classmethod
    def for_meeting(
        cls,
        *,
        owner_id: UUID,
        meeting_id: UUID,
        cleanup_generation: str,
    ) -> TranscriptIndexCleanupEnvelope:
        return cls._for_scope(
            owner_id=owner_id,
            meeting_id=meeting_id,
            transcript_id=None,
            reason=TranscriptIndexCleanupReason.MEETING_DELETED,
            cleanup_generation=cleanup_generation,
        )

    @classmethod
    def for_revision(
        cls,
        *,
        owner_id: UUID,
        meeting_id: UUID,
        transcript_id: UUID,
        cleanup_generation: str,
    ) -> TranscriptIndexCleanupEnvelope:
        return cls._for_scope(
            owner_id=owner_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            reason=TranscriptIndexCleanupReason.REVISION_SUPERSEDED,
            cleanup_generation=cleanup_generation,
        )

    @classmethod
    def _for_scope(
        cls,
        *,
        owner_id: UUID,
        meeting_id: UUID,
        transcript_id: UUID | None,
        reason: TranscriptIndexCleanupReason,
        cleanup_generation: str,
    ) -> TranscriptIndexCleanupEnvelope:
        source_id = str(transcript_id) if transcript_id is not None else "all-revisions"
        identity = (
            f"{owner_id}:{meeting_id}:{source_id}:{reason.value}:{cleanup_generation}"
        )
        job_id = uuid5(_CLEANUP_JOB_NAMESPACE, identity)
        return cls(
            event_id=uuid5(_CLEANUP_EVENT_NAMESPACE, str(job_id)),
            job_id=job_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            reason=reason,
            cleanup_generation=cleanup_generation,
        )


class TranscriptIndexCleanupExecutionRequest(BaseModel):
    """Worker-to-Search request; scope authority is only the signed header."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    envelope: TranscriptIndexCleanupEnvelope


class TranscriptIndexCleanupResult(BaseModel):
    """No-count receipt; avoids disclosing whether other scoped points existed."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    event_id: CanonicalUUID
    job_id: CanonicalUUID
    meeting_id: CanonicalUUID
    transcript_id: CanonicalUUID | None
    reason: TranscriptIndexCleanupReason
    status: Literal["deleted"]

    @model_validator(mode="after")
    def validate_scope(self) -> TranscriptIndexCleanupResult:
        if (
            self.reason is TranscriptIndexCleanupReason.MEETING_DELETED
            and self.transcript_id is not None
        ) or (
            self.reason is TranscriptIndexCleanupReason.REVISION_SUPERSEDED
            and self.transcript_id is None
        ):
            raise ValueError("Cleanup receipt scope does not match its reason.")
        return self


__all__ = [
    "TRANSCRIPT_CLEANUP_EVENT_TYPE",
    "TRANSCRIPT_CLEANUP_PROVIDER",
    "TRANSCRIPT_CLEANUP_MODEL",
    "TRANSCRIPT_CLEANUP_MODEL_DIGEST",
    "TRANSCRIPT_CLEANUP_DIMENSIONS",
    "TRANSCRIPT_CLEANUP_COLLECTION",
    "TRANSCRIPT_CLEANUP_GENERATION",
    "TranscriptIndexCleanupReason",
    "TranscriptIndexCleanupEnvelope",
    "TranscriptIndexCleanupExecutionRequest",
    "TranscriptIndexCleanupResult",
]
