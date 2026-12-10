"""Separate model-suggested identities from owner-confirmed identities.

Tasks keep the transcript-level assignee name as an unverified, display-only
suggestion. Follow-up drafts keep model-suggested recipients separately from
owner-confirmed ``recipients`` and record when the owner confirmed them.
Existing rows are not rewritten: their recipients have unknown provenance and
remain unconfirmed (``recipients_confirmed_at IS NULL``) until the owner
confirms them.

Revision ID: 0017_participant_identity_policy
Revises: 0016_transcript_work_indexes
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0017_participant_identity_policy"
down_revision: Union[str, None] = "0016_transcript_work_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("suggested_assignee_name", sa.Text(), nullable=True),
    )
    op.create_check_constraint(
        "ck_tasks_suggested_assignee_name_length",
        "tasks",
        "suggested_assignee_name IS NULL OR char_length(suggested_assignee_name) <= 200",
    )
    op.add_column(
        "followups",
        sa.Column(
            "suggested_recipients",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "followups",
        sa.Column(
            "recipients_confirmed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("followups", "recipients_confirmed_at")
    op.drop_column("followups", "suggested_recipients")
    op.drop_constraint(
        "ck_tasks_suggested_assignee_name_length", "tasks", type_="check"
    )
    op.drop_column("tasks", "suggested_assignee_name")
