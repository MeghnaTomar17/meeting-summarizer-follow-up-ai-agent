"""Add revision-bound transcript indexing lifecycle records.

Revision ID: 0012_transcript_index_jobs
Revises: 0011_meeting_timezone
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0012_transcript_index_jobs"
down_revision: Union[str, None] = "0011_meeting_timezone"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "transcript_index_jobs",
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("meeting_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("transcript_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("embedding_generation", sa.String(length=180), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("failure_category", sa.String(length=40), nullable=True),
        sa.Column("failure_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_token", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'superseded')",
            name="ck_transcript_index_jobs_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND max_attempts >= 1 AND attempt_count <= max_attempts",
            name="ck_transcript_index_jobs_attempts",
        ),
        sa.CheckConstraint(
            "(status = 'running' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND completed_at IS NULL) "
            "OR (status <> 'running' AND lease_token IS NULL AND lease_expires_at IS NULL)",
            name="ck_transcript_index_jobs_lease_state",
        ),
        sa.CheckConstraint(
            "(status IN ('completed', 'failed', 'superseded') AND completed_at IS NOT NULL) "
            "OR (status IN ('pending', 'running') AND completed_at IS NULL)",
            name="ck_transcript_index_jobs_completion_time",
        ),
        sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["transcript_id"], ["transcripts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("job_id"),
        sa.UniqueConstraint(
            "meeting_id",
            "transcript_id",
            "embedding_generation",
            name="uq_transcript_index_jobs_source_generation",
        ),
    )
    op.create_index(
        "ix_transcript_index_jobs_status_created_at",
        "transcript_index_jobs",
        ["status", "created_at"],
    )
    op.create_index(
        "ix_transcript_index_jobs_meeting_id",
        "transcript_index_jobs",
        ["meeting_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_transcript_index_jobs_meeting_id", table_name="transcript_index_jobs")
    op.drop_index(
        "ix_transcript_index_jobs_status_created_at",
        table_name="transcript_index_jobs",
    )
    op.drop_table("transcript_index_jobs")
