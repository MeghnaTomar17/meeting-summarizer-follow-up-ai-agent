"""Persist an explicitly configured timezone on meetings.

Revision ID: 0011_meeting_timezone
Revises: 0010_outbox_ambiguous_recovery
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0011_meeting_timezone"
down_revision: Union[str, None] = "0010_outbox_ambiguous_recovery"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "meetings",
        sa.Column("timezone_name", sa.String(length=128), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("meetings", "timezone_name")
