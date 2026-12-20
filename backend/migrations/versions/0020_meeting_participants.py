"""Add owner-managed meeting participants and a same-meeting task reference.

``meeting_participants`` holds canonical per-meeting identities. Existing
``meetings.participants`` names are copied (de-duplicated ignoring case, never
merged by anything else) as unconfirmed ``meeting_form`` entries; the JSONB
column is kept and continues to mirror the current display names.

``tasks.assignee_participant_id`` references a participant of the *same
meeting* through a composite foreign key, and is cleared (not the meeting_id)
if the participant is deleted, so no dangling reference can exist.

Downgrade drops the new column and table. Any owner edits to participants
(names, emails, confirmations, merges) are lost; the mirrored names in
``meetings.participants`` remain.

Revision ID: 0020_meeting_participants
Revises: 0019_google_delivery
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0020_meeting_participants"
down_revision: Union[str, None] = "0019_google_delivery"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "meeting_participants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "meeting_id",
            sa.Uuid(),
            sa.ForeignKey(
                "meetings.id",
                name="fk_meeting_participants_meeting_id_meetings",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("original_name", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name_corrected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "aliases",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("id", "meeting_id", name="uq_meeting_participants_id_meeting"),
        sa.CheckConstraint(
            "char_length(btrim(display_name)) BETWEEN 1 AND 200",
            name="ck_meeting_participants_display_name",
        ),
        sa.CheckConstraint(
            "char_length(btrim(original_name)) BETWEEN 1 AND 200",
            name="ck_meeting_participants_original_name",
        ),
        sa.CheckConstraint(
            "email IS NULL OR (email = lower(email) AND char_length(email) <= 254 "
            "AND email ~ '^[^@[:space:]]+@[^@[:space:]]+$')",
            name="ck_meeting_participants_email",
        ),
        sa.CheckConstraint(
            "source IN ('meeting_form', 'owner_added')",
            name="ck_meeting_participants_source",
        ),
        sa.CheckConstraint("version >= 1", name="ck_meeting_participants_version"),
    )
    op.create_index(
        "ix_meeting_participants_meeting_id", "meeting_participants", ["meeting_id"]
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_meeting_participants_meeting_name "
        "ON meeting_participants (meeting_id, lower(btrim(display_name)))"
    )
    op.create_index(
        "uq_meeting_participants_meeting_email",
        "meeting_participants",
        ["meeting_id", "email"],
        unique=True,
        postgresql_where=sa.text("email IS NOT NULL"),
    )

    # Copy existing listed names. One row per (meeting, lower-cased name); the
    # first spelling wins. Blank or over-long entries are skipped, not guessed.
    op.execute(
        """
        INSERT INTO meeting_participants
            (id, meeting_id, display_name, original_name, source)
        SELECT gen_random_uuid(), picked.meeting_id, picked.name, picked.name,
               'meeting_form'
        FROM (
            SELECT DISTINCT ON (m.id, lower(btrim(p.name)))
                   m.id AS meeting_id, btrim(p.name) AS name
            FROM meetings m
            CROSS JOIN LATERAL jsonb_array_elements_text(m.participants) WITH ORDINALITY
                 AS p(name, position)
            WHERE jsonb_typeof(m.participants) = 'array'
              AND char_length(btrim(p.name)) BETWEEN 1 AND 200
            ORDER BY m.id, lower(btrim(p.name)), p.position
        ) AS picked
        """
    )

    op.add_column(
        "tasks", sa.Column("assignee_participant_id", sa.Uuid(), nullable=True)
    )
    op.create_index(
        "ix_tasks_assignee_participant", "tasks", ["assignee_participant_id"]
    )
    # Same-meeting reference; on participant deletion only the participant
    # column is cleared (PostgreSQL 15+ column-list form).
    op.execute(
        "ALTER TABLE tasks ADD CONSTRAINT fk_tasks_assignee_participant_same_meeting "
        "FOREIGN KEY (assignee_participant_id, meeting_id) "
        "REFERENCES meeting_participants (id, meeting_id) "
        "ON DELETE SET NULL (assignee_participant_id)"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE tasks DROP CONSTRAINT fk_tasks_assignee_participant_same_meeting"
    )
    op.drop_index("ix_tasks_assignee_participant", table_name="tasks")
    op.drop_column("tasks", "assignee_participant_id")
    op.drop_table("meeting_participants")
