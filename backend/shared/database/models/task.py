"""ORM model for meeting action items."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum as SQLEnum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.database.base import Base
from shared.database.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class TaskStatus(str, Enum):
    """Persisted task lifecycle states from the shared API contract."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An action item extracted from or associated with a meeting."""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_meeting_status", "meeting_id", "status"),
        Index("ix_tasks_assignee_status", "assignee_id", "status"),
        Index("ix_tasks_assignee_participant", "assignee_participant_id"),
        CheckConstraint("version >= 1", name="ck_tasks_version"),
        # A task may only reference a participant of its own meeting. The
        # migration adds ON DELETE SET NULL (assignee_participant_id) for this
        # constraint, which SQLAlchemy's DDL validation cannot express.
        ForeignKeyConstraint(
            ["assignee_participant_id", "meeting_id"],
            ["meeting_participants.id", "meeting_participants.meeting_id"],
            name="fk_tasks_assignee_participant_same_meeting",
        ),
        CheckConstraint(
            "suggested_assignee_name IS NULL "
            "OR char_length(suggested_assignee_name) <= 200",
            name="ck_tasks_suggested_assignee_name_length",
        ),
    )

    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "meetings.id",
            name="fk_tasks_meeting_id_meetings",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_tasks_assignee_id_users",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    # Owner-chosen participant of this meeting (display identity, not a login).
    assignee_participant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    # Transcript-level name proposed by the AI. Display-only and never an
    # identity: only an owner-confirmed, eligibility-checked assignee_id is.
    suggested_assignee_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Optimistic-concurrency token for owner edits; AI persistence never touches it.
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    # field -> {"original": <value before the owner's first change>, "at": ISO time}
    owner_edits: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    status: Mapped[TaskStatus] = mapped_column(
        SQLEnum(
            TaskStatus,
            name="task_status",
            native_enum=True,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
        default=TaskStatus.OPEN,
        server_default=TaskStatus.OPEN.value,
    )

    meeting: Mapped["Meeting"] = relationship("Meeting", back_populates="tasks")
    assignee: Mapped["User | None"] = relationship(
        "User", back_populates="assigned_tasks"
    )


class TaskCompletionEvent(Base):
    """One database-recorded entry into done, retained across reopening."""

    __tablename__ = "task_completion_events"
    __table_args__ = (Index("ix_task_completion_time", "completed_at", "task_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
