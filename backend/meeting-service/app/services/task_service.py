"""Domain use cases for meeting tasks."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.participant_repository import ParticipantRepository
from app.repositories.task_repository import TaskRepository
from app.services.meeting_service import MeetingService
from app.services.participant_identity import (
    INELIGIBLE_ASSIGNEE_MESSAGE,
    AssigneeEligibility,
)
from shared.database.models.task import Task, TaskStatus as ORMTaskStatus
from shared.exceptions.common import ConflictError, NotFoundError
from shared.exceptions.common import ValidationError as AppValidationError
from shared.utils.deadlines import DeadlineRepresentationError, deadline_instant
from shared.schemas.task import TaskBase, TaskInDB, TaskStatus as SchemaTaskStatus
from shared.schemas.task import TaskUpdate


STALE_TASK_MESSAGE = "This task was changed elsewhere. Reload and try again."


class TaskService:
    """Coordinate task validation, ownership, persistence, and commits."""

    def __init__(
        self,
        session: AsyncSession,
        task_repository: TaskRepository,
        meeting_service: MeetingService,
        assignee_eligibility: AssigneeEligibility | None = None,
        participant_repository: ParticipantRepository | None = None,
    ) -> None:
        self._session = session
        self._participant_repository = participant_repository or ParticipantRepository(session)
        self._task_repository = task_repository
        self._meeting_service = meeting_service
        # Without an eligibility checker every assignment is rejected
        # (fail closed); clearing an assignee is always allowed.
        self._assignee_eligibility = assignee_eligibility

    async def create_task(
        self,
        payload: TaskBase,
        authenticated_user_id: UUID,
    ) -> TaskInDB:
        meeting = await self._meeting_service.require_owned_meeting(
            payload.meeting_id, authenticated_user_id
        )
        assignee_id = (
            await self._eligible_assignee(meeting, payload.assignee_id)
            if payload.assignee_id is not None
            else None
        )
        # Owner-created tasks carry no AI suggestion; only the processing
        # result path records suggested_assignee_name.
        task = Task(
            meeting_id=meeting.id,
            title=payload.title,
            description=payload.description,
            assignee_id=assignee_id,
            due_at=payload.due_at,
            status=ORMTaskStatus.OPEN,
        )
        created = await self._task_repository.create(task)
        await self._session.commit()
        return (await self._present([created]))[0]

    async def get_task(
        self,
        task_id: str,
        authenticated_user_id: UUID,
    ) -> TaskInDB:
        task = await self._task_repository.get_by_id(
            self._parse_uuid(task_id, "task ID")
        )
        if task is None:
            raise NotFoundError("Task not found.")
        await self._meeting_service.require_owned_meeting(
            str(task.meeting_id), authenticated_user_id
        )
        return (await self._present([task]))[0]

    async def list_tasks(
        self,
        meeting_id: str,
        authenticated_user_id: UUID,
        *,
        status: SchemaTaskStatus | str | None = None,
    ) -> list[TaskInDB]:
        meeting = await self._meeting_service.require_owned_meeting(
            meeting_id, authenticated_user_id
        )
        orm_status = self._to_orm_status(status) if status is not None else None
        tasks = await self._task_repository.list_by_meeting_id(
            meeting.id, status=orm_status
        )
        return await self._present(tasks)

    async def update_task(
        self,
        task_id: str,
        payload: TaskUpdate,
        authenticated_user_id: UUID,
    ) -> TaskInDB:
        task = await self._task_repository.get_by_id(
            self._parse_uuid(task_id, "task ID")
        )
        if task is None:
            raise NotFoundError("Task not found.")
        # Authorize, then serialize edits of this meeting (participant changes
        # take the same lock) and re-read the task under its own row lock.
        # Authorize first without a lock, so a non-owner can never hold the owner's lock.
        await self._meeting_service.require_owned_meeting(
            str(task.meeting_id), authenticated_user_id
        )
        meeting = await self._meeting_service.require_owned_meeting(
            str(task.meeting_id), authenticated_user_id, for_update=True
        )
        task = await self._task_repository.get_by_id(task.id, for_update=True)
        if task is None:
            raise NotFoundError("Task not found.")

        changes = payload.model_dump(exclude_unset=True)
        expected_version = changes.pop("expected_version", None)
        if not changes:
            return (await self._present([task]))[0]
        if expected_version is not None and expected_version != task.version:
            raise ConflictError(STALE_TASK_MESSAGE)

        # Validate and resolve every input first, so a rejected field leaves the
        # task entirely untouched.
        new_user = task.assignee_id
        if "assignee_id" in changes:
            value = changes["assignee_id"]
            new_user = (
                await self._eligible_assignee(meeting, value) if value is not None else None
            )
        new_participant = task.assignee_participant_id
        if "assignee_participant_id" in changes:
            new_participant = await self._meeting_participant(
                meeting.id, changes["assignee_participant_id"]
            )
        new_due = task.due_at
        if "due" in changes:
            new_due = self._resolve_due(meeting, changes["due"])
        elif "due_at" in changes:
            new_due = changes["due_at"]
        new_status = (
            self._to_orm_status(changes["status"]) if "status" in changes else task.status
        )

        now = datetime.now(timezone.utc)
        # Deep copy: a nested entry changed in place would make the assignment look unchanged to the ORM.
        edits: dict[str, Any] = copy.deepcopy(task.owner_edits or {})
        changed = False

        def record(field_name: str, before: Any) -> None:
            nonlocal changed
            changed = True
            edits.setdefault(field_name, {"original": before, "at": now.isoformat()})

        if "title" in changes and changes["title"] != task.title:
            record("title", task.title)
            task.title = changes["title"]
        if "description" in changes and changes["description"] != task.description:
            record("description", task.description)
            task.description = changes["description"]
        if new_user != task.assignee_id:
            changed = True
            task.assignee_id = new_user
        unassigning = "assignee_participant_id" in changes and new_participant is None
        if new_participant != task.assignee_participant_id:
            record(
                "assignee",
                str(task.assignee_participant_id) if task.assignee_participant_id else None,
            )
            task.assignee_participant_id = new_participant
        if unassigning and task.suggested_assignee_name:
            # An explicit "no assignee" is the owner's decision and must stay authoritative: the AI's
            # old suggestion would otherwise reappear in the UI, in analytics and in answers, and hide
            # the task from "unassigned" questions. The suggestion is kept only as provenance here.
            record("assignee", None)
            edits["assignee"].setdefault("original_suggestion", task.suggested_assignee_name)
            task.suggested_assignee_name = None
        if new_due != task.due_at:
            record("due_at", task.due_at.isoformat() if task.due_at else None)
            task.due_at = new_due
        if new_status != task.status:
            changed = True
            task.status = new_status

        if not changed:
            return (await self._present([task]))[0]
        task.owner_edits = edits
        task.version += 1
        updated = await self._task_repository.update(task)
        await self._session.commit()
        return (await self._present([updated]))[0]

    async def _meeting_participant(self, meeting_id: UUID, value: str | None) -> UUID | None:
        """Only a participant of this very meeting; anything else looks ineligible."""
        if value is None:
            return None
        try:
            participant_id = UUID(value)
        except (TypeError, ValueError):
            raise AppValidationError(INELIGIBLE_ASSIGNEE_MESSAGE) from None
        participant = await self._participant_repository.get(meeting_id, participant_id)
        if participant is None:
            raise AppValidationError(INELIGIBLE_ASSIGNEE_MESSAGE)
        return participant.id

    @staticmethod
    def _resolve_due(meeting, due: dict[str, Any] | None) -> datetime | None:
        if due is None:
            return None
        if not meeting.timezone_name:
            raise AppValidationError(
                "This meeting has no timezone, so a deadline cannot be set."
            )
        try:
            return deadline_instant(
                due["day"], due.get("at"), meeting.timezone_name
            ).due_at
        except DeadlineRepresentationError:
            raise AppValidationError(
                "That date and time does not exist in the meeting's timezone."
            ) from None

    async def _present(self, tasks: list[Task]) -> list[TaskInDB]:
        by_meeting: dict[UUID, set[UUID]] = {}
        for task in tasks:
            if task.assignee_participant_id is not None:
                by_meeting.setdefault(task.meeting_id, set()).add(task.assignee_participant_id)
        names: dict[UUID, str] = {}
        for meeting_id, ids in by_meeting.items():
            names.update(await self._participant_repository.names_for(meeting_id, ids))
        return [
            self._to_in_db(task, names.get(task.assignee_participant_id))
            if task.assignee_participant_id is not None
            else self._to_in_db(task)
            for task in tasks
        ]

    async def _eligible_assignee(self, meeting, value: str) -> UUID:
        assignee_id = self._parse_uuid(value, "assignee ID")
        if self._assignee_eligibility is None:
            raise AppValidationError(INELIGIBLE_ASSIGNEE_MESSAGE)
        await self._assignee_eligibility.require_eligible(meeting, assignee_id)
        return assignee_id

    @staticmethod
    def _parse_uuid(value: str, field_name: str) -> UUID:
        try:
            return UUID(value)
        except (TypeError, ValueError) as error:
            raise AppValidationError(f"Invalid {field_name}.") from error

    @staticmethod
    def _to_orm_status(status: SchemaTaskStatus | str) -> ORMTaskStatus:
        value = status.value if isinstance(status, SchemaTaskStatus) else status
        try:
            return ORMTaskStatus(value)
        except (TypeError, ValueError) as error:
            raise AppValidationError("Invalid task status.") from error

    @staticmethod
    def _to_in_db(task: Task, participant_name: str | None = None) -> TaskInDB:
        return TaskInDB(
            id=str(task.id),
            meeting_id=str(task.meeting_id),
            title=task.title,
            description=task.description,
            assignee_id=str(task.assignee_id) if task.assignee_id is not None else None,
            suggested_assignee_name=task.suggested_assignee_name,
            assignee_participant_id=(
                str(task.assignee_participant_id)
                if task.assignee_participant_id is not None
                else None
            ),
            assignee_participant_name=participant_name,
            version=task.version or 1,
            owner_edited_fields=sorted((task.owner_edits or {}).keys()),
            due_at=task.due_at,
            status=SchemaTaskStatus(task.status.value),
            created_at=task.created_at,
            updated_at=task.updated_at,
        )
