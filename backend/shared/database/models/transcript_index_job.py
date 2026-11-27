"""Durable source-of-truth state for one transcript indexing generation."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid5

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from shared.database.base import Base
from shared.database.mixins import TimestampMixin


_TRANSCRIPT_INDEX_JOB_NAMESPACE = UUID("b7e04e35-bfea-4a2e-80c8-39d0f565eed8")


class TranscriptIndexJobRecord(TimestampMixin, Base):
    """Index state is distinct from AI processing and bound to an immutable source."""

    __tablename__ = "transcript_index_jobs"
    __table_args__ = (
        UniqueConstraint(
            "meeting_id",
            "transcript_id",
            "embedding_generation",
            name="uq_transcript_index_jobs_source_generation",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'superseded')",
            name="ck_transcript_index_jobs_status",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND max_attempts >= 1 AND attempt_count <= max_attempts",
            name="ck_transcript_index_jobs_attempts",
        ),
        CheckConstraint(
            "(status = 'running' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND completed_at IS NULL) "
            "OR (status <> 'running' AND lease_token IS NULL AND lease_expires_at IS NULL)",
            name="ck_transcript_index_jobs_lease_state",
        ),
        CheckConstraint(
            "(status IN ('completed', 'failed', 'superseded') AND completed_at IS NOT NULL) "
            "OR (status IN ('pending', 'running') AND completed_at IS NULL)",
            name="ck_transcript_index_jobs_completion_time",
        ),
        Index("ix_transcript_index_jobs_status_created_at", "status", "created_at"),
        Index("ix_transcript_index_jobs_meeting_id", "meeting_id"),
        Index(
            "ix_transcript_index_jobs_pending_due",
            "next_attempt_at",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_transcript_index_jobs_expired_lease",
            "lease_expires_at",
            "created_at",
            postgresql_where=text("status = 'running'"),
        ),
    )

    job_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    meeting_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    transcript_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("transcripts.id", ondelete="CASCADE"), nullable=False
    )
    owner_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    embedding_generation: Mapped[str] = mapped_column(String(180), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    failure_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    failure_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_token: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)

    @staticmethod
    def deterministic_job_id(
        owner_id: UUID,
        meeting_id: UUID,
        transcript_id: UUID,
        embedding_generation: str,
    ) -> UUID:
        identity = f"{owner_id}:{meeting_id}:{transcript_id}:{embedding_generation}"
        return uuid5(_TRANSCRIPT_INDEX_JOB_NAMESPACE, identity)


__all__ = ["TranscriptIndexJobRecord"]
