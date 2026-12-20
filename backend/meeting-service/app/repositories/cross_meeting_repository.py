"""Owner-scoped structured queries used by cross-meeting intelligence."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Date, and_, case, cast, column, exists, func, or_, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from shared.database.models.decision import Decision
from shared.database.models.meeting import Meeting
from shared.database.models.meeting_insight import MeetingInsight
from shared.database.models.meeting_participant import MeetingParticipant
from shared.database.models.task import Task, TaskStatus
from shared.schemas.cross_meeting import StructuredTaskFilter


class CrossMeetingRepository:
    """Query structured evidence only through meetings owned by the caller."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_meetings(
        self, owner_id: UUID, *, since: datetime | None, until: datetime | None,
        page: int, page_size: int, meeting_id: UUID | None = None,
    ) -> tuple[list[Meeting], int]:
        return await self._list_page(
            Meeting, owner_id, timestamp=Meeting.scheduled_at,
            since=since, until=until, page=page, page_size=page_size,
            meeting_id=meeting_id,
        )

    async def list_tasks(
        self, owner_id: UUID, *, since: datetime | None, until: datetime | None,
        task_filter: StructuredTaskFilter, as_of: datetime,
        page: int, page_size: int, meeting_id: UUID | None = None,
        due_on: date | None = None, unassigned_only: bool = False,
        statuses: list[TaskStatus] | None = None, assignee: str | None = None,
    ) -> tuple[list[Task], int]:
        filters: list[Any] = []
        if statuses:
            filters.append(Task.status.in_(tuple(statuses)))
        if assignee:
            filters.append(self._assignee_matches(assignee))
        if due_on is not None:
            # The calendar day in each task's own meeting timezone. UTC when none is set, and also when
            # this database does not know the stored name (the app validates names with Python's tz
            # data, which can be newer than the server's), so one odd meeting never fails the query.
            known_zone = select(column("name")).select_from(table("pg_timezone_names")).where(
                column("name") == Meeting.timezone_name
            ).exists()
            local_day = cast(
                func.timezone(case((known_zone, Meeting.timezone_name), else_="UTC"), Task.due_at), Date
            )
            filters.extend((Task.due_at.is_not(None), local_day == due_on))
        if unassigned_only:
            filters.extend((
                Task.assignee_id.is_(None),
                Task.assignee_participant_id.is_(None),
                Task.suggested_assignee_name.is_(None),
            ))
        if task_filter == StructuredTaskFilter.UNRESOLVED:
            filters.append(Task.status.in_((TaskStatus.OPEN, TaskStatus.IN_PROGRESS)))
        elif task_filter == StructuredTaskFilter.OVERDUE:
            filters.extend((
                Task.due_at.is_not(None),
                Task.due_at < as_of,
                Task.status.notin_((TaskStatus.DONE, TaskStatus.CANCELLED)),
            ))
        return await self._list_page(
            Task, owner_id, timestamp=Task.created_at, since=since, until=until,
            page=page, page_size=page_size, filters=filters, meeting_id=meeting_id,
        )

    async def list_decisions(
        self, owner_id: UUID, *, since: datetime | None, until: datetime | None,
        page: int, page_size: int, meeting_id: UUID | None = None,
    ) -> tuple[list[Decision], int]:
        return await self._list_page(
            Decision, owner_id, timestamp=Decision.created_at, since=since,
            until=until, page=page, page_size=page_size, meeting_id=meeting_id,
        )

    async def list_insights(
        self, owner_id: UUID, *, since: datetime | None, until: datetime | None,
        page: int, page_size: int, meeting_id: UUID | None = None,
    ) -> tuple[list[MeetingInsight], int]:
        return await self._list_page(
            MeetingInsight, owner_id, timestamp=MeetingInsight.created_at,
            since=since, until=until, page=page, page_size=page_size,
            meeting_id=meeting_id,
        )

    @staticmethod
    def _name_matches(column: Any, key: str) -> Any:
        """Whole name or a leading first name, case-insensitive; ``key`` is bound, never inlined."""
        escaped = key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        lowered = func.lower(func.btrim(column))
        return or_(lowered == key, lowered.like(escaped + " %", escape="\\"))

    @classmethod
    def _assignee_matches(cls, assignee: str) -> Any:
        """The owner's choice wins; the AI suggestion only counts while none was chosen."""
        key = " ".join(assignee.split()).lower()
        chosen = exists(
            select(1).where(
                MeetingParticipant.id == Task.assignee_participant_id,
                MeetingParticipant.meeting_id == Task.meeting_id,
                cls._name_matches(MeetingParticipant.display_name, key),
            )
        )
        suggested = and_(
            Task.assignee_participant_id.is_(None),
            cls._name_matches(Task.suggested_assignee_name, key),
        )
        return or_(chosen, suggested)

    async def task_context(
        self, owner_id: UUID, tasks: list[Task]
    ) -> tuple[dict[UUID, str], dict[UUID, str | None]]:
        """Participant names and meeting timezones for one page of owner-scoped tasks."""
        participant_ids = {t.assignee_participant_id for t in tasks if t.assignee_participant_id}
        meeting_ids = {t.meeting_id for t in tasks}
        names: dict[UUID, str] = {}
        zones: dict[UUID, str | None] = {}
        if participant_ids:
            result = await self._session.execute(
                select(MeetingParticipant.id, MeetingParticipant.display_name)
                .join(Meeting, Meeting.id == MeetingParticipant.meeting_id)
                .where(MeetingParticipant.id.in_(participant_ids), Meeting.created_by == owner_id)
            )
            names = {row[0]: row[1] for row in result.all()}
        if meeting_ids:
            result = await self._session.execute(
                select(Meeting.id, Meeting.timezone_name)
                .where(Meeting.id.in_(meeting_ids), Meeting.created_by == owner_id)
            )
            zones = {row[0]: row[1] for row in result.all()}
        return names, zones

    async def _list_page(
        self,
        model: Any,
        owner_id: UUID,
        *,
        timestamp: Any,
        since: datetime | None,
        until: datetime | None,
        page: int,
        page_size: int,
        filters: list[Any] | None = None,
        meeting_id: UUID | None = None,
    ) -> tuple[list[Any], int]:
        """Use one parent join and distinct IDs to keep evidence rows unique."""
        predicates = [Meeting.created_by == owner_id, Meeting.deleted_at.is_(None)]
        if meeting_id is not None:
            predicates.append(Meeting.id == meeting_id)
        if model is not Meeting:
            predicates.append(model.meeting_id == Meeting.id)
        if since is not None:
            predicates.append(timestamp >= since)
        if until is not None:
            predicates.append(timestamp < until)
        predicates.extend(filters or [])

        source = select(model).select_from(model)
        count_source = select(func.count(func.distinct(model.id))).select_from(model)
        if model is not Meeting:
            source = source.join(Meeting, model.meeting_id == Meeting.id)
            count_source = count_source.join(Meeting, model.meeting_id == Meeting.id)
        source = source.where(*predicates).distinct()
        count_source = count_source.where(*predicates)

        if model is Meeting:
            source = source.order_by(
                Meeting.scheduled_at.desc().nullslast(),
                Meeting.created_at.desc(), Meeting.id.desc(),
            )
        else:
            source = source.order_by(timestamp.desc(), model.id.desc())
        source = source.offset((page - 1) * page_size).limit(page_size)

        rows_result = await self._session.execute(source)
        count_result = await self._session.execute(count_source)
        return list(rows_result.scalars().all()), int(count_result.scalar_one())


__all__ = ["CrossMeetingRepository"]
