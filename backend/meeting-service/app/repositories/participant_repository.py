"""PostgreSQL data access for owner-managed meeting participants."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import Text, cast, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models.meeting_participant import MeetingParticipant
from shared.database.models.task import Task


class ParticipantRepository:
    """Every query is scoped by meeting; callers authorize the meeting first."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_meeting(self, meeting_id: UUID) -> list[MeetingParticipant]:
        result = await self._session.execute(
            select(MeetingParticipant)
            .where(MeetingParticipant.meeting_id == meeting_id)
            .order_by(
                MeetingParticipant.created_at,
                func.lower(MeetingParticipant.display_name),
                MeetingParticipant.id,
            )
        )
        return list(result.scalars().all())

    async def get(
        self, meeting_id: UUID, participant_id: UUID
    ) -> MeetingParticipant | None:
        result = await self._session.execute(
            select(MeetingParticipant).where(
                MeetingParticipant.id == participant_id,
                MeetingParticipant.meeting_id == meeting_id,
            )
        )
        return result.scalar_one_or_none()

    async def names_for(
        self, meeting_id: UUID, participant_ids: set[UUID]
    ) -> dict[UUID, str]:
        """Current display names for participants of one meeting."""
        if not participant_ids:
            return {}
        result = await self._session.execute(
            select(MeetingParticipant.id, MeetingParticipant.display_name).where(
                MeetingParticipant.meeting_id == meeting_id,
                MeetingParticipant.id.in_(participant_ids),
            )
        )
        return {row[0]: row[1] for row in result.all()}

    async def find_by_name_key(
        self, meeting_id: UUID, key: str, *, exclude_id: UUID | None = None
    ) -> MeetingParticipant | None:
        statement = select(MeetingParticipant).where(
            MeetingParticipant.meeting_id == meeting_id,
            func.lower(func.btrim(MeetingParticipant.display_name)) == key,
        )
        if exclude_id is not None:
            statement = statement.where(MeetingParticipant.id != exclude_id)
        return (await self._session.execute(statement)).scalars().first()

    async def find_by_email(
        self, meeting_id: UUID, email: str, *, exclude_id: UUID | None = None
    ) -> MeetingParticipant | None:
        statement = select(MeetingParticipant).where(
            MeetingParticipant.meeting_id == meeting_id,
            MeetingParticipant.email == email,
        )
        if exclude_id is not None:
            statement = statement.where(MeetingParticipant.id != exclude_id)
        return (await self._session.execute(statement)).scalars().first()

    async def add(self, participant: MeetingParticipant) -> MeetingParticipant:
        self._session.add(participant)
        await self._session.flush()
        return participant

    async def add_initial(
        self, meeting_id: UUID, names: list[str]
    ) -> list[MeetingParticipant]:
        """Create the listed-at-creation entries (names are already normalized)."""
        rows = [
            MeetingParticipant(
                meeting_id=meeting_id,
                display_name=name,
                original_name=name,
                source="meeting_form",
            )
            for name in names
        ]
        if rows:
            self._session.add_all(rows)
            await self._session.flush()
        return rows

    async def delete(self, participant: MeetingParticipant) -> None:
        await self._session.execute(
            delete(MeetingParticipant).where(MeetingParticipant.id == participant.id)
        )
        self._session.expunge(participant)

    async def count_assigned_tasks(self, meeting_id: UUID, participant_id: UUID) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(Task)
            .where(
                Task.meeting_id == meeting_id,
                Task.assignee_participant_id == participant_id,
            )
        )
        return int(result.scalar_one())

    async def reassign_tasks(
        self, meeting_id: UUID, from_id: UUID, to_id: UUID | None
    ) -> int:
        """Move (or clear, when ``to_id`` is None) task references in one statement."""
        values: dict = {"assignee_participant_id": to_id, "version": Task.version + 1}
        if to_id is None:
            # The owner confirmed "unassign": that decision is authoritative, so the AI's old
            # suggestion must not reappear as an assignee. It stays only in the edit provenance.
            # (Expressions on the right-hand side see the row's values from before this update.)
            base = func.coalesce(
                Task.owner_edits["assignee"],
                func.jsonb_build_object(
                    "original", cast(str(from_id), Text),
                    "at", cast(datetime.now(timezone.utc).isoformat(), Text),
                ),
            )
            entry = base.op("||")(func.jsonb_build_object(
                "original_suggestion",
                func.coalesce(base.op("->")("original_suggestion"), func.to_jsonb(Task.suggested_assignee_name)),
            ))
            values["suggested_assignee_name"] = None
            values["owner_edits"] = Task.owner_edits.op("||")(func.jsonb_build_object("assignee", entry))
        # Bump the version too, so a task form opened before the change is
        # rejected as stale instead of silently re-applying the old assignee.
        result = await self._session.execute(
            update(Task)
            .where(Task.meeting_id == meeting_id, Task.assignee_participant_id == from_id)
            .values(**values)
        )
        return int(result.rowcount or 0)
