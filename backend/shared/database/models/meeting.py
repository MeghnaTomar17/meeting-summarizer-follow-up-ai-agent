"""
Purpose: ORM model for persisted meetings.
Service ownership: meeting-service.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import DateTime, Enum as SQLEnum, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.database.base import Base
from shared.database.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class MeetingStatus(str, Enum):
    """Coarse meeting lifecycle projection; processing jobs are authoritative."""

    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class Meeting(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Meeting domain entity."""

    __tablename__ = "meetings"
    __table_args__ = (Index("ix_meetings_deleted_at_id", "deleted_at", "id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )

    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )

    title: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    scheduled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    timezone_name: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # Durable soft-delete intent; public reads exclude rows with a tombstone.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    participants: Mapped[list[Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )

    status: Mapped[MeetingStatus] = mapped_column(
        SQLEnum(
            MeetingStatus,
            name="meeting_status",
            native_enum=True,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
        default=MeetingStatus.PENDING,
        server_default=MeetingStatus.PENDING.value,
    )

    transcripts: Mapped[list["Transcript"]] = relationship(
        "Transcript",
        back_populates="meeting",
        cascade="all, delete-orphan",
    )
    summaries: Mapped[list["Summary"]] = relationship(
        "Summary",
        back_populates="meeting",
        cascade="all, delete-orphan",
    )
    tasks: Mapped[list["Task"]] = relationship(
        "Task",
        back_populates="meeting",
        cascade="all, delete-orphan",
    )
    decisions: Mapped[list["Decision"]] = relationship(
        "Decision",
        back_populates="meeting",
        cascade="all, delete-orphan",
    )
    followups: Mapped[list["Followup"]] = relationship(
        "Followup",
        back_populates="meeting",
        cascade="all, delete-orphan",
    )
    insights: Mapped[list["MeetingInsight"]] = relationship(
        "MeetingInsight",
        back_populates="meeting",
        cascade="all, delete-orphan",
    )
