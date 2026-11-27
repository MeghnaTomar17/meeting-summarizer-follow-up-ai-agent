"""Allow the durable outbox to reference AI or transcript-index jobs.

Revision ID: 0013_transcript_index_outbox
Revises: 0012_transcript_index_jobs
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0013_transcript_index_outbox"
down_revision: Union[str, None] = "0012_transcript_index_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "job_outbox_events",
        sa.Column("processing_job_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "job_outbox_events",
        sa.Column("transcript_index_job_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    # Preserve every existing AI event before replacing the old polymorphic FK.
    op.execute(
        "UPDATE job_outbox_events SET processing_job_id = job_id "
        "WHERE event_type = 'ai.processing.requested.v1'"
    )
    op.drop_constraint(
        "job_outbox_events_job_id_fkey", "job_outbox_events", type_="foreignkey"
    )
    op.create_foreign_key(
        "fk_job_outbox_events_processing_job_id",
        "job_outbox_events",
        "processing_jobs",
        ["processing_job_id"],
        ["job_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_job_outbox_events_transcript_index_job_id",
        "job_outbox_events",
        "transcript_index_jobs",
        ["transcript_index_job_id"],
        ["job_id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        "ck_job_outbox_events_typed_job",
        "job_outbox_events",
        "(processing_job_id IS NOT NULL AND transcript_index_job_id IS NULL "
        "AND job_id = processing_job_id AND event_type = 'ai.processing.requested.v1') OR "
        "(processing_job_id IS NULL AND transcript_index_job_id IS NOT NULL "
        "AND job_id = transcript_index_job_id AND event_type = 'transcript.indexing.requested.v1')",
    )
    op.create_index(
        "ix_job_outbox_events_transcript_index_job_id",
        "job_outbox_events",
        ["transcript_index_job_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_job_outbox_events_transcript_index_job_id",
        table_name="job_outbox_events",
    )
    op.drop_constraint(
        "ck_job_outbox_events_typed_job", "job_outbox_events", type_="check"
    )
    op.drop_constraint(
        "fk_job_outbox_events_transcript_index_job_id",
        "job_outbox_events",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_job_outbox_events_processing_job_id",
        "job_outbox_events",
        type_="foreignkey",
    )
    op.execute("DELETE FROM job_outbox_events WHERE event_type = 'transcript.indexing.requested.v1'")
    op.drop_column("job_outbox_events", "transcript_index_job_id")
    op.drop_column("job_outbox_events", "processing_job_id")
    op.create_foreign_key(
        "job_outbox_events_job_id_fkey",
        "job_outbox_events",
        "processing_jobs",
        ["job_id"],
        ["job_id"],
        ondelete="CASCADE",
    )
