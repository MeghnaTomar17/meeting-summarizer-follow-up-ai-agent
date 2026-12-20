"""ORM model for persisted, reviewable follow-up email drafts."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, Enum as SQLEnum, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.database.base import Base
from shared.database.mixins import UUIDPrimaryKeyMixin


class FollowupStatus(str, Enum):
    """Persisted delivery states from the shared API contract."""

    DRAFT = "draft"
    SCHEDULED = "scheduled"
    SENT = "sent"
    FAILED = "failed"


class Followup(UUIDPrimaryKeyMixin, Base):
    """A generated follow-up email associated with a meeting."""

    __tablename__ = "followups"
    __table_args__ = (Index("ix_followups_meeting_id", "meeting_id"),)

    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "meetings.id",
            name="fk_followups_meeting_id_meetings",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    body_html: Mapped[str] = mapped_column(Text, nullable=False)
    # Owner-confirmed addresses only. Model output never lands here.
    recipients: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    # Untrusted {"name", "email"} suggestions from the AI, shown for review.
    suggested_recipients: Mapped[list[dict[str, str | None]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    # Set when the meeting owner confirms the recipient list; NULL means the
    # list is unconfirmed (including all rows created before migration 0017).
    recipients_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[FollowupStatus] = mapped_column(
        SQLEnum(
            FollowupStatus,
            name="followup_status",
            native_enum=True,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
        default=FollowupStatus.DRAFT,
        server_default=FollowupStatus.DRAFT.value,
    )
    delivery_attempt: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), unique=True)
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    scheduled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )

    meeting: Mapped["Meeting"] = relationship("Meeting", back_populates="followups")
