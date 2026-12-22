"""Opt-in PostgreSQL checks for owner task editing (Gate C).

Runs the real TaskService, ParticipantService and AI result persistence against
an explicitly approved, migrated (head 0021), disposable PostgreSQL target.
Skipped unless RUN_POSTGRES_INTEGRATION=1 and the test-target variables are set.
"""

from __future__ import annotations

import asyncio
import os
import sys
import unittest
import uuid
from datetime import date, datetime, time, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from backend.tests.integration_target_safety import validate_postgres_target

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@unittest.skipUnless(
    os.environ.get("RUN_POSTGRES_INTEGRATION") == "1",
    "Set RUN_POSTGRES_INTEGRATION=1 to run PostgreSQL integration tests",
)
class TaskEditingPostgresTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        for key in list(sys.modules):
            if key == "app" or key.startswith("app."):
                del sys.modules[key]
        while str(MEETING_ROOT) in sys.path:
            sys.path.remove(str(MEETING_ROOT))
        sys.path.insert(0, str(MEETING_ROOT))
        from shared.config.base import get_base_settings
        from shared.database.session import get_session_factory, init_database

        settings = get_base_settings()
        url, _ = validate_postgres_target(
            test_url=os.environ.get("POSTGRES_INTEGRATION_TEST_DATABASE_URL"),
            application_url=os.environ.get("DATABASE_URL"),
            expected_host=os.environ.get("POSTGRES_TEST_EXPECTED_HOST"),
            expected_port=os.environ.get("POSTGRES_TEST_EXPECTED_PORT"),
            expected_database=os.environ.get("POSTGRES_TEST_EXPECTED_DATABASE"),
        )
        await init_database(
            url,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout,
            pool_recycle=settings.database_pool_recycle,
            echo=False,
        )
        self.session_factory = get_session_factory()
        self.owner, self.other_owner, self.org = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        self.meeting_ids: list[uuid.UUID] = []

    async def asyncTearDown(self) -> None:
        from shared.database.models.meeting import Meeting
        from shared.database.session import close_database
        from sqlalchemy import delete

        try:
            async with self.session_factory() as session:
                if self.meeting_ids:
                    await session.execute(delete(Meeting).where(Meeting.id.in_(self.meeting_ids)))
                    await session.commit()
        finally:
            await close_database()

    # ---- helpers ----------------------------------------------------------
    def _services(self, session):
        from app.repositories.meeting_repository import MeetingRepository
        from app.repositories.participant_repository import ParticipantRepository
        from app.repositories.task_repository import TaskRepository
        from app.repositories.transcript_repository import TranscriptRepository
        from app.services.meeting_service import MeetingService
        from app.services.participant_service import ParticipantService
        from app.services.task_service import TaskService

        meetings = MeetingService(session, MeetingRepository(session), TranscriptRepository(session))
        meetings._organization_authorization = AsyncMock()
        return (
            TaskService(session, TaskRepository(session), meetings),
            ParticipantService(session, ParticipantRepository(session), meetings),
            meetings,
        )

    async def _meeting(self, names, *, owner=None, tz="Asia/Kolkata") -> str:
        from shared.schemas.meeting import MeetingCreateRequest

        async with self.session_factory() as session:
            _, _, meetings = self._services(session)
            created = await meetings.create_meeting(
                MeetingCreateRequest(
                    organization_id=str(self.org), title="Infra", participants=names, timezone_name=tz
                ),
                owner or self.owner,
            )
        self.meeting_ids.append(uuid.UUID(created.id))
        return created.id

    async def _ai_task(self, meeting_id, title="Set up cost dashboard", suggested="Ananya") -> str:
        from shared.database.models.task import Task

        task_id = uuid.uuid4()
        async with self.session_factory() as session:
            session.add(Task(id=task_id, meeting_id=uuid.UUID(meeting_id), title=title,
                             suggested_assignee_name=suggested,
                             due_at=datetime(2026, 12, 27, 18, 29, 59, 999999, tzinfo=timezone.utc)))
            await session.commit()
        return str(task_id)

    async def _update(self, task_id, payload, *, user=None):
        async with self.session_factory() as session:
            tasks, _, _ = self._services(session)
            return await tasks.update_task(task_id, payload, user or self.owner)

    async def _get(self, task_id, *, user=None):
        async with self.session_factory() as session:
            tasks, _, _ = self._services(session)
            return await tasks.get_task(task_id, user or self.owner)

    async def _participants(self, meeting_id, *, user=None):
        async with self.session_factory() as session:
            _, participants, _ = self._services(session)
            return {p.display_name: p for p in
                    (await participants.list_participants(meeting_id, user or self.owner)).items}

    # ---- tests ------------------------------------------------------------
    async def test_assign_rename_and_clear_a_participant_keep_the_ai_suggestion(self) -> None:
        from shared.schemas.participant import ParticipantUpdate
        from shared.schemas.task import TaskUpdate

        meeting_id = await self._meeting(["Ananya", "Dev"])
        people = await self._participants(meeting_id)
        task_id = await self._ai_task(meeting_id)

        assigned = await self._update(
            task_id, TaskUpdate(assignee_participant_id=people["Dev"].id, expected_version=1))
        self.assertEqual((assigned.assignee_participant_id, assigned.assignee_participant_name),
                         (people["Dev"].id, "Dev"))
        self.assertEqual(assigned.suggested_assignee_name, "Ananya")  # AI suggestion unchanged
        self.assertEqual((assigned.version, assigned.owner_edited_fields), (2, ["assignee"]))
        self.assertIsNone(assigned.assignee_id)  # a participant is not a login

        # Renaming the participant is reflected on the task (single source of truth).
        async with self.session_factory() as session:
            _, participants, _ = self._services(session)
            await participants.update_participant(
                meeting_id, people["Dev"].id,
                ParticipantUpdate(expected_version=1, display_name="Dev Patel"), self.owner)
        self.assertEqual((await self._get(task_id)).assignee_participant_name, "Dev Patel")

        cleared = await self._update(task_id, TaskUpdate(assignee_participant_id=None, expected_version=2))
        self.assertIsNone(cleared.assignee_participant_id)
        # The owner's "no assignee" is authoritative: the old AI suggestion no longer shows anywhere.
        self.assertIsNone(cleared.suggested_assignee_name)
        self.assertEqual(cleared.version, 3)
        self.assertIn("assignee", cleared.owner_edited_fields)
        async with self.session_factory() as session:
            from shared.database.models.task import Task
            row = await session.get(Task, uuid.UUID(task_id))
            self.assertEqual(row.owner_edits["assignee"]["original_suggestion"], "Ananya")  # provenance kept

    async def test_rejecting_an_ai_suggestion_with_no_participant_is_recorded_and_idempotent(self) -> None:
        from shared.schemas.task import TaskUpdate

        meeting_id = await self._meeting(["Ananya"])
        task_id = await self._ai_task(meeting_id, title="Suggested only")  # suggestion "Ananya", no participant
        self.assertEqual((await self._get(task_id)).suggested_assignee_name, "Ananya")
        rejected = await self._update(task_id, TaskUpdate(assignee_participant_id=None, expected_version=1))
        self.assertIsNone(rejected.suggested_assignee_name)
        self.assertEqual(rejected.version, 2)
        again = await self._update(task_id, TaskUpdate(assignee_participant_id=None, expected_version=2))
        self.assertEqual(again.version, 2)  # nothing left to change

        # Every downstream reader agrees: the task is unassigned, not "suggested Ananya".
        from app.repositories.cross_meeting_repository import CrossMeetingRepository
        from app.services.cross_meeting_service import CrossMeetingService
        from shared.schemas.cross_meeting import CrossMeetingDataQuery
        async with self.session_factory() as session:
            service = CrossMeetingService(CrossMeetingRepository(session))
            listed = await service.query(CrossMeetingDataQuery(page_size=100, unassigned_only=True, meeting_id=uuid.UUID(meeting_id)), owner_id=self.owner)
            self.assertEqual([t.title for t in listed.tasks.items], ["Suggested only"])
            # An explicit owner rejection is authoritative, not an unknown assignee.
            self.assertEqual((listed.tasks.items[0].assignee_name, listed.tasks.items[0].assignee_source), (None, "owner"))
            by_name = await service.query(CrossMeetingDataQuery(page_size=100, assignee="Ananya", meeting_id=uuid.UUID(meeting_id)), owner_id=self.owner)
            self.assertEqual(by_name.tasks.pagination.total, 0)

    async def test_only_participants_of_this_meeting_can_be_assigned_and_nothing_is_half_applied(self) -> None:
        from shared.exceptions.common import ValidationError
        from shared.schemas.task import TaskUpdate

        mine = await self._meeting(["Ananya"])
        theirs = await self._meeting(["Rival"], owner=self.other_owner)
        foreign = (await self._participants(theirs, user=self.other_owner))["Rival"]
        task_id = await self._ai_task(mine)
        for candidate in (foreign.id, str(uuid.uuid4()), "not-a-uuid", "Ananya"):
            with self.subTest(candidate=candidate[:8]), self.assertRaises(ValidationError):
                await self._update(task_id, TaskUpdate(
                    title="Should not stick", assignee_participant_id=candidate, expected_version=1))
        task = await self._get(task_id)
        self.assertEqual((task.title, task.version, task.owner_edited_fields),
                         ("Set up cost dashboard", 1, []))

    async def test_stale_versions_and_concurrent_edits_never_overwrite(self) -> None:
        from shared.exceptions.common import ConflictError
        from shared.schemas.task import TaskUpdate

        meeting_id = await self._meeting(["Ananya"])
        task_id = await self._ai_task(meeting_id)
        await self._update(task_id, TaskUpdate(title="First", expected_version=1))
        with self.assertRaises(ConflictError):
            await self._update(task_id, TaskUpdate(title="Stale", expected_version=1))
        self.assertEqual((await self._get(task_id)).title, "First")

        async def edit(index):
            try:
                await self._update(task_id, TaskUpdate(title=f"Racer {index}", expected_version=2))
                return "ok"
            except ConflictError:
                return "conflict"

        results = await asyncio.gather(*(edit(i) for i in range(4)))
        self.assertEqual(sorted(results), ["conflict"] * 3 + ["ok"])
        self.assertEqual((await self._get(task_id)).version, 3)

    async def test_deadlines_are_resolved_in_the_meeting_timezone_with_explicit_precision(self) -> None:
        from shared.exceptions.common import ValidationError
        from shared.schemas.task import TaskDue, TaskUpdate
        from shared.utils.deadlines import is_date_only

        meeting_id = await self._meeting(["Ananya"])
        task_id = await self._ai_task(meeting_id)
        version = 1

        timed = await self._update(task_id, TaskUpdate(
            due=TaskDue(day=date(2026, 12, 22), at=time(17, 0)), expected_version=version))
        self.assertEqual(timed.due_at, datetime(2026, 12, 22, 11, 30, tzinfo=timezone.utc))
        self.assertFalse(is_date_only(timed.due_at))
        self.assertEqual(timed.owner_edited_fields, ["due_at"])

        day_only = await self._update(task_id, TaskUpdate(
            due=TaskDue(day=date(2026, 12, 23)), expected_version=timed.version))
        self.assertEqual(day_only.due_at, datetime(2026, 12, 23, 18, 29, 59, 999999, tzinfo=timezone.utc))
        self.assertTrue(is_date_only(day_only.due_at))

        removed = await self._update(task_id, TaskUpdate(due=None, expected_version=day_only.version))
        self.assertIsNone(removed.due_at)

        # No timezone on the meeting: refuse instead of inventing one.
        no_tz = await self._meeting(["Ananya"], tz=None)
        other_task = await self._ai_task(no_tz)
        with self.assertRaises(ValidationError):
            await self._update(other_task, TaskUpdate(due=TaskDue(day=date(2026, 12, 23)), expected_version=1))
        # A local time skipped by a clock change does not exist.
        ny = await self._meeting(["Ananya"], tz="America/New_York")
        ny_task = await self._ai_task(ny)
        with self.assertRaises(ValidationError):
            await self._update(ny_task, TaskUpdate(
                due=TaskDue(day=date(2026, 3, 8), at=time(2, 30)), expected_version=1))

    async def test_first_edit_records_the_original_and_status_changes_are_not_content_edits(self) -> None:
        from shared.database.models.task import Task
        from shared.schemas.task import TaskStatus, TaskUpdate

        meeting_id = await self._meeting(["Ananya"])
        task_id = await self._ai_task(meeting_id, title="AI title")
        one = await self._update(task_id, TaskUpdate(title="Owner title", description="Notes", expected_version=1))
        two = await self._update(task_id, TaskUpdate(title="Owner title 2", expected_version=one.version))
        self.assertEqual(two.owner_edited_fields, ["description", "title"])
        async with self.session_factory() as session:
            row = await session.get(Task, uuid.UUID(task_id))
            self.assertEqual(row.owner_edits["title"]["original"], "AI title")  # first original kept
            self.assertIsNone(row.owner_edits["description"]["original"])
        # No-op edits do not bump the version.
        same = await self._update(task_id, TaskUpdate(title="Owner title 2", expected_version=two.version))
        self.assertEqual(same.version, two.version)
        # Status needs no version and is not recorded as a content edit.
        done = await self._update(task_id, TaskUpdate(status=TaskStatus.DONE))
        self.assertEqual((done.status, done.owner_edited_fields), (TaskStatus.DONE, ["description", "title"]))
        self.assertEqual(done.version, two.version + 1)
        reopened = await self._update(task_id, TaskUpdate(status=TaskStatus.OPEN))
        self.assertEqual(reopened.status, TaskStatus.OPEN)

    async def test_other_owner_cannot_read_or_edit(self) -> None:
        from shared.exceptions.common import ForbiddenError
        from shared.schemas.task import TaskUpdate

        meeting_id = await self._meeting(["Ananya"])
        task_id = await self._ai_task(meeting_id)
        with self.assertRaises(ForbiddenError):
            await self._update(task_id, TaskUpdate(title="Hijack", expected_version=1), user=self.other_owner)
        with self.assertRaises(ForbiddenError):
            await self._get(task_id, user=self.other_owner)
        self.assertEqual((await self._get(task_id)).title, "Set up cost dashboard")

    async def test_ai_reprocessing_adds_tasks_but_never_changes_an_owner_edited_one(self) -> None:
        from app.services.processing_result_persistence import persist_processing_result
        from shared.schemas.task import TaskUpdate

        meeting_id = await self._meeting(["Ananya", "Dev"])
        people = await self._participants(meeting_id)
        task_id = await self._ai_task(meeting_id)
        edited = await self._update(task_id, TaskUpdate(
            title="Owner title", assignee_participant_id=people["Dev"].id, expected_version=1))

        transcript_id = uuid.uuid4()
        job = SimpleNamespace(meeting_id=uuid.UUID(meeting_id), transcript_id=transcript_id,
                              requested_operations=["tasks"])
        result = {"meeting_id": meeting_id, "transcript_id": str(transcript_id),
                  "requested_operations": ["tasks"],
                  "results": [{"operation": "tasks", "status": "completed", "output": {"items": [
                      {"meeting_id": meeting_id, "title": "Set up cost dashboard",
                       "suggested_assignee_name": "Ananya"}]}}]}
        async with self.session_factory() as session:
            await persist_processing_result(session, job, result)
            await session.commit()

        async with self.session_factory() as session:
            tasks, _, meetings = self._services(session)
            listed = await tasks.list_tasks(meeting_id, self.owner)
        by_id = {t.id: t for t in listed}
        self.assertEqual(len(listed), 2)  # AI persistence only ever appends
        kept = by_id[task_id]
        self.assertEqual((kept.title, kept.assignee_participant_name, kept.version),
                         ("Owner title", "Dev", edited.version))
        fresh = next(t for t in listed if t.id != task_id)
        self.assertEqual((fresh.version, fresh.owner_edited_fields, fresh.assignee_participant_id),
                         (1, [], None))

    async def test_removing_or_merging_a_participant_invalidates_open_task_forms(self) -> None:
        from shared.exceptions.common import ConflictError
        from shared.schemas.participant import ParticipantMerge
        from shared.schemas.task import TaskUpdate

        meeting_id = await self._meeting(["Priya", "Priya M", "Rohan"])
        people = await self._participants(meeting_id)
        first = await self._ai_task(meeting_id, title="A")
        second = await self._ai_task(meeting_id, title="B")
        await self._update(first, TaskUpdate(assignee_participant_id=people["Priya M"].id, expected_version=1))
        await self._update(second, TaskUpdate(assignee_participant_id=people["Rohan"].id, expected_version=1))

        async with self.session_factory() as session:
            _, participants, _ = self._services(session)
            await participants.merge_participants(
                meeting_id, people["Priya M"].id,
                ParticipantMerge(into_participant_id=people["Priya"].id, expected_version=1,
                                 target_expected_version=1), self.owner)
            await participants.remove_participant(meeting_id, people["Rohan"].id, self.owner,
                                                  confirm_unassign=True, expected_version=1)
        moved, unassigned = await self._get(first), await self._get(second)
        self.assertEqual((moved.assignee_participant_name, moved.version), ("Priya", 3))
        self.assertEqual((unassigned.assignee_participant_id, unassigned.version), (None, 3))
        self.assertIsNone(unassigned.suggested_assignee_name)  # the confirmed removal is authoritative too
        async with self.session_factory() as session:
            from shared.database.models.task import Task
            row = await session.get(Task, uuid.UUID(second))
            self.assertEqual(row.owner_edits["assignee"]["original_suggestion"], "Ananya")
        with self.assertRaises(ConflictError):  # a form opened at version 2 is now stale
            await self._update(second, TaskUpdate(assignee_participant_id=people["Priya"].id, expected_version=2))

    async def test_overdue_counts_follow_the_date_only_and_timed_conventions(self) -> None:
        """A date-only deadline is overdue only after its local day ends; a timed one after its time."""
        from datetime import timedelta
        from app.repositories.analytics_repository import AnalyticsRepository
        from shared.schemas.task import TaskDue, TaskUpdate

        meeting_id = await self._meeting(["Ananya"])  # Asia/Kolkata
        date_only, timed = await self._ai_task(meeting_id, title="date only"), await self._ai_task(meeting_id, title="timed")
        await self._update(date_only, TaskUpdate(due=TaskDue(day=date(2026, 12, 22)), expected_version=1))
        await self._update(timed, TaskUpdate(due=TaskDue(day=date(2026, 12, 22), at=time(17, 0)), expected_version=1))

        async def overdue(as_of):
            async with self.session_factory() as session:
                overview = await AnalyticsRepository(session).get_overview(
                    self.owner, week_start=as_of - timedelta(days=7), week_end=as_of, as_of=as_of)
            return overview["overdue_tasks"]

        utc = lambda *a: datetime(*a, tzinfo=timezone.utc)  # noqa: E731
        self.assertEqual(await overdue(utc(2026, 12, 22, 11, 29)), 0)    # 16:59 IST: neither
        self.assertEqual(await overdue(utc(2026, 12, 22, 11, 31)), 1)    # 17:01 IST: the timed one
        self.assertEqual(await overdue(utc(2026, 12, 22, 18, 29)), 1)    # 23:59 IST: date-only still on time
        self.assertEqual(await overdue(utc(2026, 12, 22, 18, 31)), 2)    # 00:01 IST next day: both
        # The API shows exactly what the analytics compare against.
        shown = {t.title: t.due_at for t in (await self._list_tasks(meeting_id))}
        self.assertEqual(shown["date only"], utc(2026, 12, 22, 18, 29, 59, 999999))
        self.assertEqual(shown["timed"], utc(2026, 12, 22, 11, 30))

    async def _list_tasks(self, meeting_id):
        async with self.session_factory() as session:
            tasks, _, _ = self._services(session)
            return await tasks.list_tasks(meeting_id, self.owner)

    async def test_overview_records_show_the_owner_assigned_participant(self) -> None:
        from app.repositories.analytics_repository import AnalyticsRepository
        from app.services.analytics_service import AnalyticsService
        from shared.schemas.task import TaskStatus, TaskUpdate

        meeting_id = await self._meeting(["Ananya", "Dev"])
        people = await self._participants(meeting_id)
        task_id = await self._ai_task(meeting_id)
        assigned = await self._update(task_id, TaskUpdate(assignee_participant_id=people["Dev"].id, expected_version=1))
        self.assertEqual(assigned.assignee_participant_name, "Dev")
        async def record(category):
            async with self.session_factory() as session:
                service = AnalyticsService(AnalyticsRepository(session))
                result = await service.overview_records(self.owner, category=category, page=1, page_size=50)
                foreign = await service.overview_records(self.other_owner, category=category, page=1, page_size=50)
                self.assertNotIn(task_id, {str(r.id) for r in foreign.items})
                return next(r for r in result.items if str(r.id) == task_id)

        opened = await record("open_tasks")
        self.assertEqual(opened.assignee_participant_name, "Dev")
        self.assertEqual(opened.meeting_timezone, "Asia/Kolkata")
        self.assertEqual(opened.suggested_assignee_name, "Ananya")
        self.assertEqual(opened.due_at, assigned.due_at)
        self.assertEqual(opened.created_at, assigned.created_at)
        self.assertIsNone(opened.completed_at)
        self.assertIsNone(opened.assignee_id)
        self.assertIsNone(opened.assignee_email)

        done = await self._update(task_id, TaskUpdate(status=TaskStatus.DONE))
        completed = await record("completed_tasks")
        self.assertEqual(completed.assignee_participant_name, "Dev")
        self.assertEqual(completed.created_at, opened.created_at)
        self.assertEqual(completed.due_at, opened.due_at)
        self.assertIsNotNone(completed.completed_at)
        self.assertGreaterEqual(completed.completed_at, opened.created_at)
        from sqlalchemy import func, select
        from shared.database.models.task import TaskCompletionEvent
        async with self.session_factory() as session:
            event_time = await session.scalar(select(func.max(TaskCompletionEvent.completed_at)).where(
                TaskCompletionEvent.task_id == uuid.UUID(task_id)))
        self.assertEqual(completed.completed_at, event_time)

        await self._update(task_id, TaskUpdate(assignee_participant_id=None, expected_version=done.version))
        cleared = await record("completed_tasks")
        self.assertIsNone(cleared.assignee_participant_name)
        self.assertIsNone(cleared.suggested_assignee_name)  # Explicit owner unassignment suppresses the AI suggestion.
        self.assertEqual(cleared.completed_at, completed.completed_at)


if __name__ == "__main__":
    unittest.main()
