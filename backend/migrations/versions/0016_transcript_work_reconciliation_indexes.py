"""Add indexes for bounded transcript-work reconciliation queries.

Revision ID: 0016_transcript_work_indexes
Revises: 0015_transcript_cleanup_jobs
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0016_transcript_work_indexes"
down_revision: Union[str, None] = "0015_transcript_cleanup_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_transcript_index_jobs_pending_due",
        "transcript_index_jobs",
        ["next_attempt_at", "created_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_transcript_index_jobs_expired_lease",
        "transcript_index_jobs",
        ["lease_expires_at", "created_at"],
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index(
        "ix_transcript_index_cleanup_jobs_pending_due",
        "transcript_index_cleanup_jobs",
        ["next_attempt_at", "created_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_transcript_index_cleanup_jobs_expired_lease",
        "transcript_index_cleanup_jobs",
        ["lease_expires_at", "created_at"],
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_transcript_index_cleanup_jobs_expired_lease",
        table_name="transcript_index_cleanup_jobs",
    )
    op.drop_index(
        "ix_transcript_index_cleanup_jobs_pending_due",
        table_name="transcript_index_cleanup_jobs",
    )
    op.drop_index(
        "ix_transcript_index_jobs_expired_lease",
        table_name="transcript_index_jobs",
    )
    op.drop_index(
        "ix_transcript_index_jobs_pending_due",
        table_name="transcript_index_jobs",
    )
