"""Persist transcript-index cleanup intent and typed outbox events.

Revision ID: 0015_transcript_cleanup_jobs
Revises: 0014_meeting_tombstone
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0015_transcript_cleanup_jobs"
down_revision: Union[str, None] = "0014_meeting_tombstone"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "transcript_index_cleanup_jobs",
        sa.Column("job_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "meeting_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("meetings.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "transcript_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transcripts.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("cleanup_generation", sa.String(180), nullable=False),
        sa.Column("schema_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("failure_category", sa.String(40), nullable=True),
        sa.Column("failure_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_token", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="ck_transcript_index_cleanup_jobs_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND max_attempts >= 1 AND attempt_count <= max_attempts",
            name="ck_transcript_index_cleanup_jobs_attempts",
        ),
        sa.CheckConstraint(
            "(status = 'running' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND completed_at IS NULL) OR "
            "(status <> 'running' AND lease_token IS NULL AND lease_expires_at IS NULL)",
            name="ck_transcript_index_cleanup_jobs_lease_state",
        ),
        sa.CheckConstraint(
            "(status IN ('completed', 'failed') AND completed_at IS NOT NULL) OR "
            "(status IN ('pending', 'running') AND completed_at IS NULL)",
            name="ck_transcript_index_cleanup_jobs_completion_time",
        ),
        sa.CheckConstraint(
            "(reason = 'meeting_deleted' AND transcript_id IS NULL) OR "
            "(reason = 'revision_superseded' AND transcript_id IS NOT NULL)",
            name="ck_transcript_index_cleanup_jobs_scope",
        ),
    )
    op.create_index(
        "ix_transcript_index_cleanup_jobs_eligible",
        "transcript_index_cleanup_jobs",
        ["status", "next_attempt_at", "created_at"],
    )
    op.create_index(
        "ix_transcript_index_cleanup_jobs_meeting",
        "transcript_index_cleanup_jobs",
        ["meeting_id"],
    )

    op.add_column(
        "job_outbox_events",
        sa.Column("cleanup_job_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_job_outbox_events_cleanup_job_id",
        "job_outbox_events",
        "transcript_index_cleanup_jobs",
        ["cleanup_job_id"],
        ["job_id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(
        "ck_job_outbox_events_typed_job", "job_outbox_events", type_="check"
    )
    op.create_check_constraint(
        "ck_job_outbox_events_typed_job",
        "job_outbox_events",
        "(processing_job_id IS NOT NULL AND transcript_index_job_id IS NULL "
        "AND cleanup_job_id IS NULL AND job_id = processing_job_id "
        "AND event_type = 'ai.processing.requested.v1') OR "
        "(processing_job_id IS NULL AND transcript_index_job_id IS NOT NULL "
        "AND cleanup_job_id IS NULL AND job_id = transcript_index_job_id "
        "AND event_type = 'transcript.indexing.requested.v1') OR "
        "(processing_job_id IS NULL AND transcript_index_job_id IS NULL "
        "AND cleanup_job_id IS NOT NULL AND job_id = cleanup_job_id "
        "AND event_type = 'transcript.index.cleanup.requested.v1')",
    )
    op.create_index(
        "ix_job_outbox_events_cleanup_job_id",
        "job_outbox_events",
        ["cleanup_job_id"],
    )


def downgrade() -> None:
    # Downgrade removes cleanup intent and is data-losing for registered jobs/events.
    op.drop_index("ix_job_outbox_events_cleanup_job_id", table_name="job_outbox_events")
    op.drop_constraint(
        "ck_job_outbox_events_typed_job", "job_outbox_events", type_="check"
    )
    op.drop_constraint(
        "fk_job_outbox_events_cleanup_job_id",
        "job_outbox_events",
        type_="foreignkey",
    )
    # Current cleanup event rows cannot satisfy the prior two-type constraint.
    op.execute(
        "DELETE FROM job_outbox_events "
        "WHERE event_type = 'transcript.index.cleanup.requested.v1'"
    )
    op.drop_column("job_outbox_events", "cleanup_job_id")
    op.create_check_constraint(
        "ck_job_outbox_events_typed_job",
        "job_outbox_events",
        "(processing_job_id IS NOT NULL AND transcript_index_job_id IS NULL "
        "AND job_id = processing_job_id AND event_type = 'ai.processing.requested.v1') OR "
        "(processing_job_id IS NULL AND transcript_index_job_id IS NOT NULL "
        "AND job_id = transcript_index_job_id AND event_type = 'transcript.indexing.requested.v1')",
    )
    op.drop_index(
        "ix_transcript_index_cleanup_jobs_meeting",
        table_name="transcript_index_cleanup_jobs",
    )
    op.drop_index(
        "ix_transcript_index_cleanup_jobs_eligible",
        table_name="transcript_index_cleanup_jobs",
    )
    op.drop_table("transcript_index_cleanup_jobs")
