"""Durable retry and lease state for derived transcript-vector cleanup."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from shared.database.base import Base
from shared.database.mixins import TimestampMixin


class TranscriptIndexCleanupJobRecord(TimestampMixin, Base):
    """Separate cleanup lifecycle; never conflated with an indexing job."""

    __tablename__ = "transcript_index_cleanup_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="ck_transcript_index_cleanup_jobs_status",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND max_attempts >= 1 AND attempt_count <= max_attempts",
            name="ck_transcript_index_cleanup_jobs_attempts",
        ),
        CheckConstraint(
            "(status = 'running' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL "
            "AND completed_at IS NULL) OR "
            "(status <> 'running' AND lease_token IS NULL AND lease_expires_at IS NULL)",
            name="ck_transcript_index_cleanup_jobs_lease_state",
        ),
        CheckConstraint(
            "(status IN ('completed', 'failed') AND completed_at IS NOT NULL) OR "
            "(status IN ('pending', 'running') AND completed_at IS NULL)",
            name="ck_transcript_index_cleanup_jobs_completion_time",
        ),
        CheckConstraint(
            "(reason = 'meeting_deleted' AND transcript_id IS NULL) OR "
            "(reason = 'revision_superseded' AND transcript_id IS NOT NULL)",
            name="ck_transcript_index_cleanup_jobs_scope",
        ),
        Index(
            "ix_transcript_index_cleanup_jobs_eligible",
            "status",
            "next_attempt_at",
            "created_at",
        ),
        Index("ix_transcript_index_cleanup_jobs_meeting", "meeting_id"),
        Index(
            "ix_transcript_index_cleanup_jobs_pending_due",
            "next_attempt_at",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_transcript_index_cleanup_jobs_expired_lease",
            "lease_expires_at",
            "created_at",
            postgresql_where=text("status = 'running'"),
        ),
    )

    job_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    meeting_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("meetings.id", ondelete="RESTRICT"),
        nullable=False,
    )
    transcript_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("transcripts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    owner_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    cleanup_generation: Mapped[str] = mapped_column(String(180), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    failure_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    failure_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_token: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = ["TranscriptIndexCleanupJobRecord"]
