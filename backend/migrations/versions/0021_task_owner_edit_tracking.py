"""Track owner edits to tasks: a concurrency version and edit provenance.

``tasks.version`` is the optimistic-concurrency token for owner edits (+1 per
change). ``tasks.owner_edits`` records, per owner-edited field, the value the
task had before the owner first changed it and when, e.g.
``{"title": {"original": "Fix hooks", "at": "2026-12-20T10:00:00+00:00"}}``.
AI output is stored in the ordinary columns and ``suggested_assignee_name``;
nothing in AI persistence reads or writes these two columns.

Existing rows get version 1 and no recorded edits. Downgrade drops both columns
and so loses the edit provenance (the edited values themselves stay).

Revision ID: 0021_task_owner_edit_tracking
Revises: 0020_meeting_participants
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0021_task_owner_edit_tracking"
down_revision: Union[str, None] = "0020_meeting_participants"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
    )
    op.add_column(
        "tasks",
        sa.Column(
            "owner_edits",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.create_check_constraint("ck_tasks_version", "tasks", "version >= 1")


def downgrade() -> None:
    op.drop_constraint("ck_tasks_version", "tasks", type_="check")
    op.drop_column("tasks", "owner_edits")
    op.drop_column("tasks", "version")
