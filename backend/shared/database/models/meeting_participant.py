"""ORM model for owner-managed meeting participants.

A participant is a canonical, per-meeting identity record. ``original_name``
is the provenance of how the entry first appeared and never changes;
``display_name`` is what the owner currently wants shown. An email is only
ever typed by the owner (never inferred from a name) and ``confirmed_at`` is
set only by an explicit owner confirmation. ``meetings.participants`` remains
a derived list of current display names for existing readers.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from shared.database.base import Base
from shared.database.mixins import TimestampMixin, UUIDPrimaryKeyMixin

PARTICIPANT_SOURCES = ("meeting_form", "owner_added")


class MeetingParticipant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One person listed for a meeting, scoped to exactly that meeting."""

    __tablename__ = "meeting_participants"
    __table_args__ = (
        # Target of the same-meeting composite reference from tasks.
        UniqueConstraint("id", "meeting_id", name="uq_meeting_participants_id_meeting"),
        # Names are unique per meeting ignoring case, so two entries are never
        # silently the same person; duplicates need an explicit merge.
        Index(
            "uq_meeting_participants_meeting_name",
            "meeting_id",
            text("lower(btrim(display_name))"),
            unique=True,
        ),
        Index(
            "uq_meeting_participants_meeting_email",
            "meeting_id",
            "email",
            unique=True,
            postgresql_where=text("email IS NOT NULL"),
        ),
        CheckConstraint(
            "char_length(btrim(display_name)) BETWEEN 1 AND 200",
            name="ck_meeting_participants_display_name",
        ),
        CheckConstraint(
            "char_length(btrim(original_name)) BETWEEN 1 AND 200",
            name="ck_meeting_participants_original_name",
        ),
        CheckConstraint(
            "email IS NULL OR (email = lower(email) AND char_length(email) <= 254 "
            "AND email ~ '^[^@[:space:]]+@[^@[:space:]]+$')",
            name="ck_meeting_participants_email",
        ),
        CheckConstraint(
            "source IN ('meeting_form', 'owner_added')",
            name="ck_meeting_participants_source",
        ),
        CheckConstraint("version >= 1", name="ck_meeting_participants_version"),
    )

    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "meetings.id",
            name="fk_meeting_participants_meeting_id_meetings",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    original_name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    name_corrected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Names of entries merged into this one, kept as provenance.
    aliases: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    # Optimistic-concurrency token, incremented by every owner mutation.
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )


__all__ = ["MeetingParticipant", "PARTICIPANT_SOURCES"]
