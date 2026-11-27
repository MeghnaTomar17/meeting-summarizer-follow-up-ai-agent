"""Add a durable, non-destructive meeting deletion tombstone.

Revision ID: 0014_meeting_tombstone
Revises: 0013_transcript_index_outbox
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0014_meeting_tombstone"
down_revision: Union[str, None] = "0013_transcript_index_outbox"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "meetings",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_meetings_deleted_at_id",
        "meetings",
        ["deleted_at", "id"],
    )


def downgrade() -> None:
    # Tombstones are the only durable record that a meeting was deleted. This
    # downgrade is destructive to that intent and must be treated as such.
    op.drop_index("ix_meetings_deleted_at_id", table_name="meetings")
    op.drop_column("meetings", "deleted_at")
