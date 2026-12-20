"""Opt-in PostgreSQL checks for typed cross-meeting filters and scope (Gates E and F).

Runs the real CrossMeetingService and repository against an explicitly approved,
migrated, disposable PostgreSQL target. Skipped unless RUN_POSTGRES_INTEGRATION=1.
"""

from __future__ import annotations

import os
import sys
import unittest
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from backend.tests.integration_target_safety import validate_postgres_target

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

DATE_ONLY = {"microsecond": 999999}


@unittest.skipUnless(
    os.environ.get("RUN_POSTGRES_INTEGRATION") == "1",
    "Set RUN_POSTGRES_INTEGRATION=1 to run PostgreSQL integration tests",
)
class CrossMeetingPostgresTestCase(unittest.IsolatedAsyncioTestCase):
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
            url, pool_size=settings.database_pool_size, max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout, pool_recycle=settings.database_pool_recycle,
            echo=False,
        )
        self.session_factory = get_session_factory()
        self.owner, self.other = uuid.uuid4(), uuid.uuid4()
        self.org = uuid.uuid4()
        self.meetings: list[uuid.UUID] = []
        await self._seed()

    async def asyncTearDown(self) -> None:
        from shared.database.models.meeting import Meeting
        from shared.database.session import close_database
        from sqlalchemy import delete

        try:
            async with self.session_factory() as session:
                await session.execute(delete(Meeting).where(Meeting.id.in_(self.meetings)))
                await session.commit()
        finally:
            await close_database()

    async def _seed(self) -> None:
        from shared.database.models.decision import Decision
        from shared.database.models.meeting import Meeting
        from shared.database.models.meeting_insight import MeetingInsight
        from shared.database.models.meeting_participant import MeetingParticipant
        from shared.database.models.task import Task

        self.kolkata, self.la, self.utc_m, self.foreign = (uuid.uuid4() for _ in range(4))
        self.meetings = [self.kolkata, self.la, self.utc_m, self.foreign]
        self.priya = uuid.uuid4()
        u = lambda *a: datetime(*a, tzinfo=timezone.utc)  # noqa: E731
        end_of_day = {"microsecond": 999999}
        async with self.session_factory() as session:
            for meeting_id, owner, title, tz in (
                (self.kolkata, self.owner, "Atlas", "Asia/Kolkata"),
                (self.la, self.owner, "West coast sync", "America/Los_Angeles"),
                (self.utc_m, self.owner, "No timezone", None),
                (self.foreign, self.other, "Someone else's", "Asia/Kolkata"),
            ):
                session.add(Meeting(id=meeting_id, organization_id=self.org, created_by=owner, title=title,
                                    timezone_name=tz, participants=[]))
            await session.flush()
            session.add(MeetingParticipant(id=self.priya, meeting_id=self.kolkata, display_name="Priya Mehta",
                                           original_name="Priya", source="meeting_form"))
            await session.flush()
            self.t = {}
            specs = {
                # name: (meeting, due_at, assignee_participant, suggested)
                "ist_dec23": (self.kolkata, u(2026, 12, 23, 18, 29, 59, 999999), self.priya, "Ananya"),
                "la_dec23": (self.la, u(2026, 12, 24, 7, 59, 59, 999999), None, None),   # UTC date is Dec 24
                "ist_dec24": (self.kolkata, u(2026, 12, 24, 18, 29, 59, 999999), None, "Dev"),
                "utc_dec23": (self.utc_m, u(2026, 12, 23, 10, 0), None, None),
                "no_due": (self.kolkata, None, None, None),
                "foreign_dec23": (self.foreign, u(2026, 12, 23, 18, 29, 59, 999999), None, None),
            }
            for name, (meeting_id, due, participant, suggested) in specs.items():
                self.t[name] = uuid.uuid4()
                session.add(Task(id=self.t[name], meeting_id=meeting_id, title=name, due_at=due,
                                 assignee_participant_id=participant, suggested_assignee_name=suggested))
            for meeting_id in (self.kolkata, self.la, self.foreign):
                session.add(Decision(meeting_id=meeting_id, statement=f"decision in {meeting_id}", participants=[]))
                session.add(MeetingInsight(meeting_id=meeting_id, category="risk", title="t", description=f"insight {meeting_id}"))
            await session.commit()

    async def _query(self, **fields):
        from app.repositories.cross_meeting_repository import CrossMeetingRepository
        from app.services.cross_meeting_service import CrossMeetingService
        from shared.schemas.cross_meeting import CrossMeetingDataQuery

        async with self.session_factory() as session:
            return await CrossMeetingService(CrossMeetingRepository(session)).query(
                CrossMeetingDataQuery(page_size=100, **fields), owner_id=self.owner)

    async def test_due_on_uses_each_meetings_own_timezone_and_only_the_owners_meetings(self) -> None:
        result = await self._query(due_on=date(2026, 12, 23))
        titles = sorted(task.title for task in result.tasks.items)
        # IST 23 Dec, LA 23 Dec (whose UTC instant is already 24 Dec) and a UTC meeting; never 24 Dec IST
        # and never another owner's task.
        self.assertEqual(titles, ["ist_dec23", "la_dec23", "utc_dec23"])
        self.assertEqual(result.tasks.pagination.total, 3)
        self.assertEqual(sorted(task.title for task in (await self._query(due_on=date(2026, 12, 24))).tasks.items), ["ist_dec24"])
        self.assertEqual((await self._query(due_on=date(2026, 12, 30))).tasks.pagination.total, 0)

    async def test_an_owner_edit_is_what_the_next_query_reports(self) -> None:
        from shared.database.models.task import Task
        from sqlalchemy import update

        before = {t.title: t for t in (await self._query(meeting_id=self.kolkata)).tasks.items}
        self.assertEqual(before["ist_dec24"].assignee_source, "ai_suggestion")  # only the AI's guess so far
        async with self.session_factory() as session:
            await session.execute(update(Task).where(Task.id == self.t["ist_dec24"]).values(
                assignee_participant_id=self.priya, due_at=datetime(2026, 12, 29, 18, 29, 59, 999999, tzinfo=timezone.utc)))
            await session.commit()
        after = {t.title: t for t in (await self._query(meeting_id=self.kolkata)).tasks.items}
        self.assertEqual((after["ist_dec24"].assignee_name, after["ist_dec24"].assignee_source), ("Priya Mehta", "owner"))
        self.assertEqual([t.title for t in (await self._query(due_on=date(2026, 12, 29))).tasks.items], ["ist_dec24"])
        self.assertEqual((await self._query(due_on=date(2026, 12, 24))).tasks.pagination.total, 0)

    async def test_a_zone_the_database_does_not_know_falls_back_to_utc_instead_of_failing(self) -> None:
        from shared.database.models.meeting import Meeting
        from sqlalchemy import update

        async with self.session_factory() as session:
            await session.execute(update(Meeting).where(Meeting.id == self.utc_m).values(timezone_name="Mars/Olympus_Mons"))
            await session.commit()
        result = await self._query(due_on=date(2026, 12, 23))  # must not raise
        self.assertEqual(sorted(task.title for task in result.tasks.items), ["ist_dec23", "la_dec23", "utc_dec23"])

    async def test_the_local_day_follows_daylight_saving_changes(self) -> None:
        from shared.database.models.meeting import Meeting
        from shared.database.models.task import Task

        ny = uuid.uuid4()
        u = lambda *a: datetime(*a, tzinfo=timezone.utc)  # noqa: E731
        ids = {name: uuid.uuid4() for name in ("before_end", "after_start", "dst_day_end", "winter_end")}
        async with self.session_factory() as session:
            session.add(Meeting(id=ny, organization_id=self.org, created_by=self.owner, title="NY",
                                timezone_name="America/New_York", participants=[]))
            await session.flush()
            for name, due in (
                ("before_end", u(2026, 11, 1, 3, 59, 59, 999999)),   # EDT (UTC-4): still 31 Oct, 23:59
                ("after_start", u(2026, 11, 1, 4, 0)),               # EDT: 1 Nov 00:00
                ("dst_day_end", u(2026, 11, 2, 4, 59, 59, 999999)),  # EST (UTC-5): 1 Nov 23:59
                ("winter_end", u(2026, 12, 15, 4, 59, 59, 999999)),  # EST: 14 Dec 23:59
            ):
                session.add(Task(id=ids[name], meeting_id=ny, title=name, due_at=due))
            await session.commit()
        self.meetings.append(ny)
        titles = lambda r: sorted(t.title for t in r.tasks.items)  # noqa: E731
        self.assertEqual(titles(await self._query(due_on=date(2026, 10, 31), meeting_id=ny)), ["before_end"])
        # 1 Nov is the 25-hour day: it holds the instant after midnight EDT and the last one of EST
        self.assertEqual(titles(await self._query(due_on=date(2026, 11, 1), meeting_id=ny)), ["after_start", "dst_day_end"])
        self.assertEqual(titles(await self._query(due_on=date(2026, 12, 14), meeting_id=ny)), ["winter_end"])

    async def test_unassigned_means_no_owner_choice_no_member_and_no_ai_suggestion(self) -> None:
        result = await self._query(unassigned_only=True)
        self.assertEqual(sorted(task.title for task in result.tasks.items), ["la_dec23", "no_due", "utc_dec23"])
        combined = await self._query(unassigned_only=True, due_on=date(2026, 12, 23))
        self.assertEqual(sorted(task.title for task in combined.tasks.items), ["la_dec23", "utc_dec23"])

    async def test_task_records_carry_the_owner_chosen_or_suggested_assignee_and_the_meeting_zone(self) -> None:
        tasks = {task.title: task for task in (await self._query()).tasks.items}
        self.assertEqual((tasks["ist_dec23"].assignee_name, tasks["ist_dec23"].assignee_source), ("Priya Mehta", "owner"))
        self.assertEqual((tasks["ist_dec24"].assignee_name, tasks["ist_dec24"].assignee_source), ("Dev", "ai_suggestion"))
        self.assertEqual((tasks["no_due"].assignee_name, tasks["no_due"].assignee_source), (None, None))
        self.assertEqual(tasks["ist_dec23"].meeting_timezone, "Asia/Kolkata")
        self.assertEqual(tasks["la_dec23"].meeting_timezone, "America/Los_Angeles")
        self.assertIsNone(tasks["utc_dec23"].meeting_timezone)

    async def test_a_meeting_scope_restricts_every_evidence_type(self) -> None:
        result = await self._query(meeting_id=self.kolkata)
        self.assertEqual([m.id for m in result.meetings.items], [self.kolkata])
        self.assertEqual({t.meeting_id for t in result.tasks.items}, {self.kolkata})
        self.assertEqual({d.meeting_id for d in result.decisions.items}, {self.kolkata})
        self.assertEqual({i.meeting_id for i in result.insights.items}, {self.kolkata})
        self.assertEqual(result.tasks.pagination.total, 3)

    async def test_another_owners_meeting_id_returns_nothing_and_leaks_nothing(self) -> None:
        result = await self._query(meeting_id=self.foreign)
        for page in (result.meetings, result.tasks, result.decisions, result.insights):
            self.assertEqual((page.items, page.pagination.total), ([], 0))
        self.assertNotIn("Someone else", result.model_dump_json())

    async def test_status_filters_are_exact(self) -> None:
        from shared.database.models.task import Task, TaskStatus
        from sqlalchemy import update

        async with self.session_factory() as session:
            await session.execute(update(Task).where(Task.id == self.t["ist_dec24"]).values(status=TaskStatus.DONE))
            await session.execute(update(Task).where(Task.id == self.t["no_due"]).values(status=TaskStatus.CANCELLED))
            await session.commit()
        done = await self._query(statuses=["done"])
        self.assertEqual([t.title for t in done.tasks.items], ["ist_dec24"])
        both = await self._query(statuses=["done", "cancelled"])
        self.assertEqual(sorted(t.title for t in both.tasks.items), ["ist_dec24", "no_due"])
        active = await self._query(statuses=["open", "in_progress"])
        self.assertEqual(sorted(t.title for t in active.tasks.items), ["ist_dec23", "la_dec23", "utc_dec23"])
        self.assertNotIn("foreign_dec23", [t.title for t in active.tasks.items])

    async def test_assignee_matches_the_owners_choice_first_and_the_ai_suggestion_only_without_one(self) -> None:
        # ist_dec23: participant "Priya Mehta" chosen AND AI suggestion "Ananya".
        by_participant = await self._query(assignee="priya mehta")
        self.assertEqual([t.title for t in by_participant.tasks.items], ["ist_dec23"])
        self.assertEqual([t.title for t in (await self._query(assignee="Priya")).tasks.items], ["ist_dec23"])  # first name
        # The AI suggestion "Ananya" is overridden by the owner's choice, so it must not match.
        self.assertEqual((await self._query(assignee="Ananya")).tasks.pagination.total, 0)
        # With no chosen participant the AI suggestion counts.
        self.assertEqual([t.title for t in (await self._query(assignee="Dev")).tasks.items], ["ist_dec24"])
        self.assertEqual((await self._query(assignee="Dev", statuses=["done"])).tasks.pagination.total, 0)

    async def test_assignee_text_is_only_ever_a_bound_value(self) -> None:
        for hostile in ("%", "_", "Priya%", "x' OR '1'='1", "Priya Mehta'; DROP TABLE tasks; --", "\\"):
            with self.subTest(hostile=hostile):
                self.assertEqual((await self._query(assignee=hostile)).tasks.pagination.total, 0)
        # the table is intact and the real match still works
        self.assertEqual((await self._query(assignee="Priya Mehta")).tasks.pagination.total, 1)
        # a partial word is not a first-name match
        self.assertEqual((await self._query(assignee="Pri")).tasks.pagination.total, 0)

    async def test_scope_combines_with_the_other_filters_instead_of_widening_them(self) -> None:
        result = await self._query(meeting_id=self.la, due_on=date(2026, 12, 23))
        self.assertEqual([t.title for t in result.tasks.items], ["la_dec23"])
        self.assertEqual((await self._query(meeting_id=self.kolkata, due_on=date(2026, 12, 25))).tasks.pagination.total, 0)


if __name__ == "__main__":
    unittest.main()
