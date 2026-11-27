"""Versioned identity contract for durable transcript-index work."""

from __future__ import annotations

from typing import Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator


TRANSCRIPT_INDEXING_EVENT_TYPE = "transcript.indexing.requested.v1"
TRANSCRIPT_INDEXING_EVENT_NAMESPACE = UUID("95eb57e8-f67b-4f88-aa12-918bb940a968")
TRANSCRIPT_INDEX_MODEL = "qwen3-embedding:0.6b"
TRANSCRIPT_INDEX_MODEL_DIGEST = (
    "sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d"
)
TRANSCRIPT_INDEX_DIMENSIONS = 1024
TRANSCRIPT_INDEX_COLLECTION = "meeting_chunks_qwen3_v1"
TRANSCRIPT_INDEX_GENERATION = (
    f"{TRANSCRIPT_INDEX_MODEL}|{TRANSCRIPT_INDEX_MODEL_DIGEST}|"
    f"dims={TRANSCRIPT_INDEX_DIMENSIONS}|collection={TRANSCRIPT_INDEX_COLLECTION}"
)


def transcript_indexing_event_id(job_id: UUID) -> UUID:
    """Return the stable outbox identity for an indexing job."""
    return uuid5(TRANSCRIPT_INDEXING_EVENT_NAMESPACE, str(job_id))


class TranscriptIndexingJobEnvelope(BaseModel):
    """Strict queue identity; owner authority is carried by the signed subject.

    This contract deliberately contains no transcript body, owner assertion,
    status, result, or credentials. A publisher/worker must bind the signed
    owner subject to the persisted job row before acting on this identity.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    event_id: UUID
    job_id: UUID
    meeting_id: UUID
    transcript_id: UUID
    schema_version: Literal[1] = 1
    embedding_generation: str = Field(min_length=1, max_length=180)

    @field_validator("event_id", "job_id", "meeting_id", "transcript_id", mode="before")
    @classmethod
    def parse_canonical_uuid_json_values(cls, value: object) -> UUID:
        """Accept UUID instances and canonical JSON UUID strings only."""
        if isinstance(value, UUID):
            return value
        if isinstance(value, str):
            try:
                parsed = UUID(value)
            except (TypeError, ValueError):
                raise ValueError("Indexing identity must be a canonical UUID.") from None
            if str(parsed) == value:
                return parsed
        raise ValueError("Indexing identity must be a canonical UUID.")

    @field_validator("embedding_generation")
    @classmethod
    def require_supported_generation(cls, value: str) -> str:
        if value != TRANSCRIPT_INDEX_GENERATION:
            raise ValueError("Unsupported transcript indexing generation.")
        return value


__all__ = [
    "TRANSCRIPT_INDEXING_EVENT_TYPE",
    "TRANSCRIPT_INDEXING_EVENT_NAMESPACE",
    "transcript_indexing_event_id",
    "TRANSCRIPT_INDEX_MODEL",
    "TRANSCRIPT_INDEX_MODEL_DIGEST",
    "TRANSCRIPT_INDEX_DIMENSIONS",
    "TRANSCRIPT_INDEX_COLLECTION",
    "TRANSCRIPT_INDEX_GENERATION",
    "TranscriptIndexingJobEnvelope",
]
