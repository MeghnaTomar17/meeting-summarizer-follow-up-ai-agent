"""Opt-in PostgreSQL regression for JSONB topic trends and a realistic fixture."""

from __future__ import annotations

import os
import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete

from backend.tests.integration_target_safety import validate_postgres_target

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@unittest.skipUnless(
    os.environ.get("RUN_POSTGRES_INTEGRATION") == "1",
    "Set RUN_POSTGRES_INTEGRATION=1 and the explicit disposable PostgreSQL target variables.",
)
class AnalyticsPostgresIntegrationTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        for name in tuple(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        while str(MEETING_ROOT) in sys.path:
            sys.path.remove(str(MEETING_ROOT))
        sys.path.insert(0, str(MEETING_ROOT))

        from shared.config.base import get_base_settings
        from shared.database.session import get_session_factory, init_database

        settings = get_base_settings()
        test_database_url, _identity = validate_postgres_target(
            test_url=os.environ.get("POSTGRES_INTEGRATION_TEST_DATABASE_URL"),
            application_url=os.environ.get("DATABASE_URL"),
            expected_host=os.environ.get("POSTGRES_TEST_EXPECTED_HOST"),
            expected_port=os.environ.get("POSTGRES_TEST_EXPECTED_PORT"),
            expected_database=os.environ.get("POSTGRES_TEST_EXPECTED_DATABASE"),
        )
        fixture_id = os.environ.get("ANALYTICS_SAMPLE_FIXTURE_ID", "").strip()
        if not fixture_id:
            raise ValueError("ANALYTICS_SAMPLE_FIXTURE_ID is required for the analytics fixture.")
        try:
            self.fixture_id = uuid.UUID(fixture_id)
        except ValueError:
            raise ValueError("ANALYTICS_SAMPLE_FIXTURE_ID must be a UUID.") from None
        await init_database(
            test_database_url,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout,
            pool_recycle=settings.database_pool_recycle,
            echo=False,
        )
        self.session_factory = get_session_factory()
        self.owner_id = uuid.uuid5(self.fixture_id, "analytics-owner")
        self.other_owner_id = uuid.uuid5(self.fixture_id, "analytics-other-owner")
        self.organization_id = uuid.uuid5(self.fixture_id, "analytics-organization")
        self.other_organization_id = uuid.uuid5(
            self.fixture_id, "analytics-other-organization"
        )
        self.meeting_ids = [
            uuid.uuid5(self.fixture_id, f"analytics-meeting-{index}")
            for index in range(9)
        ]
        self.owner_email = f"analytics-sample-{self.fixture_id.hex}@integration.invalid"
        self.other_owner_email = f"analytics-sample-other-{self.fixture_id.hex}@integration.invalid"
        self.fixture_claimed = False

    async def asyncTearDown(self) -> None:
        from shared.database.models.meeting import Meeting
        from shared.database.models.organization import Organization
        from shared.database.models.organization_membership import OrganizationMembership
        from shared.database.models.user import User
        from shared.database.session import close_database

        try:
            if not getattr(self, "fixture_claimed", False):
                return
            async with self.session_factory() as session:
                await session.execute(
                    delete(Meeting).where(Meeting.id.in_(self.meeting_ids))
                )
                await session.execute(
                    delete(OrganizationMembership).where(
                        OrganizationMembership.organization_id == self.organization_id
                    )
                )
                await session.execute(
                    delete(Organization).where(
                        Organization.id.in_(
                            (self.organization_id, self.other_organization_id)
                        )
                    )
                )
                await session.execute(
                    delete(User).where(User.id.in_((self.owner_id, self.other_owner_id)))
                )
                await session.commit()
        finally:
            await close_database()

    async def test_trends_extract_typed_jsonb_topics_and_isolate_owner(self) -> None:
        from app.repositories.analytics_repository import AnalyticsRepository
        from app.services.analytics_service import AnalyticsService
        from shared.database.models.meeting import Meeting, MeetingStatus
        from shared.database.models.organization import Organization
        from shared.database.models.organization_membership import (
            OrganizationMembership,
            OrganizationRole,
        )
        from shared.database.models.summary import Summary
        from shared.database.models.task import Task, TaskStatus
        from shared.database.models.decision import Decision
        from shared.database.models.followup import Followup, FollowupStatus
        from shared.database.models.transcript import Transcript
        from shared.database.models.user import User
        from sqlalchemy import select

        now = datetime(2026, 11, 13, 12, tzinfo=timezone.utc)
        monday = datetime(2026, 10, 19, 12, tzinfo=timezone.utc)
        week_offsets = (-28, -28, -21, -21, -14, -14, 26, 27)
        titles = (
            "Sprint planning",
            "Product review",
            "Engineering sync",
            "Client discussion",
            "Retrospective",
            "Project kickoff",
            "Upcoming planning",
            "Upcoming client review",
        )
        topics: tuple[object, ...] = (
            ["Launch readiness", "  launch readiness  "],
            ["LAUNCH READINESS", "Roadmap"],
            [],
            {"unexpected": "root object"},
            ["Roadmap", {"topic": "ignored"}, 17, None, True, "  "],
            ["roadmap"],
            ["Planning"],
            ["Planning", "Kickoff"],
        )

        async with self.session_factory() as session:
            existing_owner = await session.scalar(
                select(User.id)
                .where(
                    (User.email.in_((self.owner_email, self.other_owner_email)))
                    | (User.id.in_((self.owner_id, self.other_owner_id)))
                )
                .limit(1)
            )
            existing_meeting = await session.scalar(
                select(Meeting.id).where(Meeting.id.in_(self.meeting_ids)).limit(1)
            )
            existing_organization = await session.scalar(
                select(Organization.id)
                .where(
                    Organization.id.in_(
                        (self.organization_id, self.other_organization_id)
                    )
                )
                .limit(1)
            )
            if any((existing_owner, existing_meeting, existing_organization)):
                self.fail(
                    "The deterministic analytics fixture identity already exists; "
                    "inspect and clean only that fixture in the approved disposable database."
                )
            self.fixture_claimed = True
            session.add_all(
                [
                    User(
                        id=self.owner_id,
                        email=self.owner_email,
                        password_hash="integration-fixture-only",
                    ),
                    User(
                        id=self.other_owner_id,
                        email=self.other_owner_email,
                        password_hash="integration-fixture-only",
                    ),
                ]
            )
            # Users must exist before organizations reference them; the models
            # declare no ORM relationship, so flush order is not inferred.
            await session.flush()
            session.add_all(
                [
                    Organization(
                        id=self.organization_id,
                        name="Analytics integration fixture",
                        personal_owner_user_id=self.owner_id,
                    ),
                    Organization(
                        id=self.other_organization_id,
                        name="Other owner integration fixture",
                        personal_owner_user_id=self.other_owner_id,
                    ),
                    OrganizationMembership(
                        organization_id=self.organization_id,
                        user_id=self.owner_id,
                        role=OrganizationRole.OWNER,
                    ),
                    OrganizationMembership(
                        organization_id=self.other_organization_id,
                        user_id=self.other_owner_id,
                        role=OrganizationRole.OWNER,
                    ),
                ]
            )
            await session.flush()
            meetings = [
                Meeting(
                    id=self.meeting_ids[index],
                    organization_id=self.organization_id,
                    created_by=self.owner_id,
                    title=titles[index],
                    description="Synthetic analytics fixture; not an AI-generated result.",
                    scheduled_at=monday + timedelta(days=week_offsets[index]),
                    participants=["Alex Morgan", "Sam Rivera"],
                    timezone_name="Asia/Kolkata",
                    status=MeetingStatus.PENDING,
                )
                for index in range(8)
            ]
            meetings.append(
                Meeting(
                    id=self.meeting_ids[8],
                    organization_id=self.other_organization_id,
                    created_by=self.other_owner_id,
                    title="Other owner private meeting",
                    scheduled_at=monday,
                    participants=["Other owner"],
                    status=MeetingStatus.PENDING,
                )
            )
            session.add_all(meetings)
            await session.flush()

            summaries = [
                Summary(
                    meeting_id=self.meeting_ids[index],
                    content=f"User-entered synthetic sample summary for {titles[index]}.",
                    key_topics=topics[index],  # type: ignore[arg-type]
                    model_provider=None,
                    model_name=None,
                    version=2 if index == 0 else 1,
                )
                for index in range(8)
            ]
            summaries.append(
                Summary(
                    meeting_id=self.meeting_ids[8],
                    content="Private owner fixture summary.",
                    key_topics=["owner-private-topic"],
                    model_provider=None,
                    model_name=None,
                    version=1,
                )
            )
            # An older version must not contribute topics for this meeting.
            summaries.append(
                Summary(
                    meeting_id=self.meeting_ids[0],
                    content="Superseded fixture summary.",
                    key_topics=["obsolete-topic"],
                    model_provider=None,
                    model_name=None,
                    version=1,
                )
            )
            session.add_all(summaries)
            session.add_all(
                [
                    Task(
                        meeting_id=self.meeting_ids[index % 8],
                        title=f"Analytics fixture action {index + 1}",
                        description="Synthetic test action; not AI-generated.",
                        status=(
                            TaskStatus.DONE
                            if index % 3 == 0
                            else TaskStatus.IN_PROGRESS
                            if index % 3 == 1
                            else TaskStatus.OPEN
                        ),
                        due_at=now + timedelta(days=index - 2),
                    )
                    for index in range(12)
                ]
                + [
                    Decision(
                        meeting_id=self.meeting_ids[index],
                        statement=f"Fixture decision {index + 1}",
                        context="Synthetic test record; not AI-generated.",
                        participants=["Alex Morgan", "Sam Rivera"],
                    )
                    for index in range(4)
                ]
                + [
                    Followup(
                        meeting_id=self.meeting_ids[index],
                        subject=f"Fixture follow-up {index + 1}",
                        body_html="<p>Synthetic test draft for analytics.</p>",
                        recipients=["reviewer@example.test"],
                        status=(
                            FollowupStatus.SCHEDULED
                            if index < 2
                            else FollowupStatus.SENT
                        ),
                        scheduled_at=now + timedelta(days=index + 1),
                        sent_at=(now - timedelta(days=1) if index >= 2 else None),
                    )
                    for index in range(4)
                ]
                + [
                    Transcript(
                        meeting_id=self.meeting_ids[index],
                        segments=[
                            {"index": 0, "speaker": "Alex Morgan", "text": "Review the plan."},
                            {"index": 1, "speaker": "Sam Rivera", "text": "Confirm the next step."},
                        ],
                        language="en",
                    )
                    for index in range(8)
                ]
            )
            # Populate all categories for the second owner so both sides of
            # the isolation check exercise real, nonempty projections.
            session.add_all([
                Task(meeting_id=self.meeting_ids[8], title="Private open action", status=TaskStatus.OPEN),
                Task(meeting_id=self.meeting_ids[8], title="Private completed action", status=TaskStatus.DONE),
                Decision(meeting_id=self.meeting_ids[8], statement="Private decision", participants=["Other owner"]),
            ])
            current_revision_id = uuid.uuid4()
            session.add(Transcript(
                id=current_revision_id, meeting_id=self.meeting_ids[0], revision_number=2,
                segments=[{"index": 0, "speaker": "Riya", "text": "Updated agenda."}],
                language="en",
            ))
            await session.commit()

            service = AnalyticsService(
                AnalyticsRepository(session), clock=lambda: now
            )
            response = await service.trends(self.owner_id, weeks=8)
            empty_response = await service.trends(uuid.uuid4(), weeks=8)
            overview = await service.overview(self.owner_id, weeks=8)
            upcoming = await service.upcoming_followups(self.owner_id)
            # Exercise the actual SQL projections through Pydantic, not fabricated tuples.
            categories = {"meetings": 8, "open_tasks": 8, "completed_tasks": 4, "decisions": 4}
            for category, expected_total in categories.items():
                first = await service.overview_records(self.owner_id, category=category, page=1, page_size=3)
                second = await service.overview_records(self.owner_id, category=category, page=2, page_size=3)
                self.assertEqual(first.pagination.total, expected_total)
                self.assertEqual(second.pagination.total, expected_total)
                self.assertEqual(first.pagination.total_pages, (expected_total + 2) // 3)
                self.assertEqual(len(first.items), 3)
                self.assertEqual(len(second.items), min(3, expected_total - 3))
                self.assertTrue({r.id for r in first.items}.isdisjoint(r.id for r in second.items))
                for record in first.items + second.items:
                    self.assertIn(record.meeting_id, self.meeting_ids[:8])
                    self.assertIsNotNone(record.created_at)
                    self.assertIsNotNone(record.scheduled_at)
                    self.assertEqual(record.meeting_timezone, "Asia/Kolkata")
                    self.assertIsNone(record.assignee_participant_name)
                    if category == "meetings":
                        index = self.meeting_ids.index(record.id)
                        self.assertEqual(record.title, titles[index])
                        self.assertEqual(record.scheduled_at, monday + timedelta(days=week_offsets[index]))
                        self.assertEqual(record.participants, [])
                    elif category == "decisions":
                        self.assertEqual(record.participants, ["Alex Morgan", "Sam Rivera"])
                        self.assertEqual(record.context, "Synthetic test record; not AI-generated.")
                    else:
                        self.assertIsNotNone(record.due_at)
                        self.assertIn(record.status, ("open", "in_progress") if category == "open_tasks" else ("done",))
                foreign = await service.overview_records(self.other_owner_id, category=category, page=1, page_size=3)
                self.assertEqual(foreign.pagination.total, 1)
                self.assertEqual([r.meeting_id for r in foreign.items], [self.meeting_ids[8]])
                model = Meeting if category == "meetings" else Decision if category == "decisions" else Task
                persisted = dict((await session.execute(select(model.id, model.created_at).where(
                    model.id.in_([r.id for r in first.items + second.items])))).all())
                self.assertEqual({r.id: r.created_at for r in first.items + second.items}, persisted)
            speakers = await service.speaker_participation(self.owner_id)
            task_completion = await service.task_completion_trends(self.owner_id)
            blockers = await service.recurring_blockers(self.owner_id)

            # A no-op update must not add an event. Reopening retains the
            # original completion and a later completion adds exactly one.
            from sqlalchemy import update
            task_id = await session.scalar(select(Task.id).where(
                Task.meeting_id == self.meeting_ids[1], Task.status == TaskStatus.IN_PROGRESS
            ).limit(1))
            self.assertIsNotNone(task_id)
            live = AnalyticsService(AnalyticsRepository(session))
            for status, expected in ((TaskStatus.DONE, 1), (TaskStatus.DONE, 1),
                                     (TaskStatus.OPEN, 1), (TaskStatus.DONE, 2)):
                await session.execute(update(Task).where(Task.id == task_id).values(status=status))
                history = await live.task_completion_trends(self.owner_id)
                self.assertEqual(sum(w.count for w in history.weeks), expected)
            foreign = await live.task_completion_trends(self.other_owner_id)
            self.assertEqual(sum(w.count for w in foreign.weeks), 0)
            await session.rollback()

        weekly = {row.week_start: row.topics for row in response.topic_trends}
        week_one = (monday - timedelta(days=28)).date()
        week_two = (monday - timedelta(days=21)).date()
        week_three = (monday - timedelta(days=14)).date()
        week_four = (now.date() - timedelta(days=now.weekday()))
        self.assertEqual(
            [(item.topic, item.count) for item in weekly[week_one]],
            # Meeting 0 repeats "launch readiness" (counted once per meeting);
            # meeting 1 adds it again plus "Roadmap".
            [("launch readiness", 2), ("roadmap", 1)],
        )
        self.assertEqual(weekly[week_two], [])
        self.assertEqual(
            [(item.topic, item.count) for item in weekly[week_three]],
            [("roadmap", 2)],
        )
        self.assertEqual(
            [(item.topic, item.count) for item in weekly[week_four]],
            [("planning", 2), ("kickoff", 1)],
        )
        flattened = {topic.topic for week in weekly.values() for topic in week}
        self.assertNotIn("obsolete-topic", flattened)
        self.assertNotIn("owner-private-topic", flattened)
        self.assertNotIn("ignored", flattened)
        self.assertTrue(all(not week.topics for week in empty_response.topic_trends))
        self.assertEqual(overview.total_meetings, 8)
        self.assertEqual(overview.decisions, 4)
        self.assertEqual(overview.open_tasks, 8)
        self.assertEqual(overview.completed_tasks, 4)
        self.assertEqual(len(upcoming.items), 2)
        self.assertEqual(speakers.total_transcripts, 8)
        self.assertEqual({row.meeting_id for row in speakers.meetings}, set(self.meeting_ids[:8]))
        revised = next(row for row in speakers.meetings if row.meeting_id == self.meeting_ids[0])
        self.assertEqual(revised.transcript_id, current_revision_id)
        self.assertEqual(revised.segment_count, 1)
        self.assertEqual([(item.speaker, item.segment_count) for item in revised.speakers],
                         [("Riya", 1)])
        self.assertTrue(task_completion.available)
        self.assertFalse(any(w.count for w in task_completion.weeks))
        self.assertEqual(blockers.recurring_blockers, [])


if __name__ == "__main__":
    unittest.main()
