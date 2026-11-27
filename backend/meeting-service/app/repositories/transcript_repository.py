"""
Purpose: PostgreSQL data access for transcripts.
Future responsibilities: Upsert segments (JSONB), fetch by meeting_id.
Service ownership: meeting-service.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models.meeting import Meeting
from shared.database.models.transcript import Transcript


class TranscriptRepository:
    """PostgreSQL data access for persisted transcripts."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_meeting_id(self, meeting_id: UUID) -> Transcript | None:
        statement = (
            select(Transcript)
            .join(Meeting, Meeting.id == Transcript.meeting_id)
            .where(Transcript.meeting_id == meeting_id, Meeting.deleted_at.is_(None))
            .order_by(Transcript.revision_number.desc(), Transcript.id.desc())
            .limit(1)
        )
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def get_revision(self, meeting_id: UUID, transcript_id: UUID) -> Transcript | None:
        statement = select(Transcript).join(Meeting, Meeting.id == Transcript.meeting_id).where(
            Transcript.meeting_id == meeting_id,
            Transcript.id == transcript_id,
            Meeting.deleted_at.is_(None),
        )
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def list_current_owned_references(
        self, owner_id: UUID, references: list[tuple[UUID, UUID]]
    ) -> set[tuple[UUID, UUID]]:
        """Resolve one bounded batch against each meeting's latest revision."""
        if not references:
            return set()
        latest_revision = (
            select(
                Transcript.meeting_id.label("meeting_id"),
                func.max(Transcript.revision_number).label("revision_number"),
            )
            .group_by(Transcript.meeting_id)
            .subquery()
        )
        requested_pairs = or_(
            *(
                and_(
                    Transcript.meeting_id == meeting_id,
                    Transcript.id == transcript_id,
                )
                for meeting_id, transcript_id in references
            )
        )
        statement = (
            select(Transcript.meeting_id, Transcript.id)
            .join(Meeting, Meeting.id == Transcript.meeting_id)
            .join(
                latest_revision,
                and_(
                    latest_revision.c.meeting_id == Transcript.meeting_id,
                    latest_revision.c.revision_number == Transcript.revision_number,
                ),
            )
        .where(Meeting.created_by == owner_id, Meeting.deleted_at.is_(None), requested_pairs)
        )
        result = await self._session.execute(statement)
        return {(row[0], row[1]) for row in result.all()}

    async def create(self, transcript: Transcript) -> Transcript:
        self._session.add(transcript)
        await self._session.flush()
        return transcript

    async def create_revision(
        self,
        meeting_id: UUID,
        *,
        segments: list[dict[str, Any]],
        language: str | None,
    ) -> Transcript:
        # Serialize revision-number allocation for this meeting. The unique
        # constraint remains the final guard against concurrent writers.
        meeting_result = await self._session.execute(
            select(Meeting.id).where(
                Meeting.id == meeting_id, Meeting.deleted_at.is_(None)
            ).with_for_update()
        )
        if meeting_result.scalar_one_or_none() is None:
            raise LookupError("Meeting not found while creating transcript revision.")
        latest_number = await self._session.scalar(
            select(func.max(Transcript.revision_number)).where(
                Transcript.meeting_id == meeting_id
            )
        )
        transcript = Transcript(
            meeting_id=meeting_id,
            revision_number=(latest_number or 0) + 1,
            segments=segments,
            language=language,
        )
        self._session.add(transcript)
        await self._session.flush()
        return transcript
