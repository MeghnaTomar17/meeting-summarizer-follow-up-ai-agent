"""Owner-scoped analytics repository and deterministic service tests."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _prepare_meeting_imports() -> None:
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    while str(MEETING_ROOT) in sys.path:
        sys.path.remove(str(MEETING_ROOT))
    sys.path.insert(0, str(MEETING_ROOT))


class _Result:
    def __init__(self, *, scalar=None, rows=()):
        self._scalar = scalar
        self._rows = list(rows)

    def scalar_one(self):
        return self._scalar

    def all(self):
        return self._rows

    def mappings(self):
        return SimpleNamespace(all=lambda: self._rows)

    def scalars(self):
        return SimpleNamespace(all=lambda: self._rows)


class AnalyticsServiceTests(unittest.TestCase):
    def setUp(self):
        _prepare_meeting_imports()

    def test_week_range_is_utc_bounded_and_zero_weeks_are_included(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        now = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)
        repository = SimpleNamespace(
            get_overview=AsyncMock(return_value={
                "total_meetings": 4,
                "weekly_rows": [(datetime(2026, 10, 12), 2)],
                "task_counts": {},
                "overdue_tasks": 0,
                "decisions": 0,
                "followup_counts": {},
                "meeting_status_counts": {},
                "processing_job_status_counts": {},
            })
        )
        result = asyncio.run(service_type(repository, clock=lambda: now).overview(uuid.uuid4(), weeks=3))
        self.assertEqual(
            [item.week_start.isoformat() for item in result.meetings_per_week],
            ["2026-10-05", "2026-10-12", "2026-10-19"],
        )
        self.assertEqual([item.count for item in result.meetings_per_week], [0, 2, 0])
        call = repository.get_overview.await_args
        self.assertEqual(call.kwargs["week_start"], datetime(2026, 10, 5, tzinfo=timezone.utc))
        self.assertEqual(call.kwargs["week_end"], datetime(2026, 10, 26, tzinfo=timezone.utc))
        self.assertEqual(call.kwargs["as_of"], now)

    def test_metrics_use_actual_status_sets_and_include_zero_statuses(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        from shared.jobs.lifecycle import JobStatus
        from shared.schemas.followup import FollowupStatus
        from shared.schemas.meeting import MeetingStatus
        from shared.schemas.task import TaskStatus

        repository = SimpleNamespace(
            get_overview=AsyncMock(return_value={
                "total_meetings": 2,
                "weekly_rows": [],
                "task_counts": {TaskStatus.OPEN: 2, TaskStatus.IN_PROGRESS: 1, TaskStatus.DONE: 3},
                "overdue_tasks": 1,
                "decisions": 4,
                "followup_counts": {FollowupStatus.SENT: 2, FollowupStatus.DRAFT: 1},
                "meeting_status_counts": {MeetingStatus.READY: 2},
                "processing_job_status_counts": {JobStatus.FAILED: 1},
            })
        )
        result = asyncio.run(service_type(repository).overview(uuid.uuid4(), weeks=1))
        self.assertEqual((result.open_tasks, result.completed_tasks, result.overdue_tasks), (3, 3, 1))
        self.assertEqual((result.decisions, result.followups), (4, 3))
        self.assertEqual(sum(result.followup_status_counts.values()), result.followups)
        self.assertEqual(result.meeting_status_counts[MeetingStatus.READY], 2)
        self.assertEqual(result.meeting_status_counts[MeetingStatus.FAILED], 0)
        self.assertEqual(result.processing_job_status_counts[JobStatus.FAILED], 1)
        self.assertEqual(result.processing_job_status_counts[JobStatus.QUEUED], 0)
        self.assertEqual(len(result.meetings_per_week), 1)

    def test_rejects_invalid_week_bounds_and_naive_clock(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        repository = SimpleNamespace(get_overview=AsyncMock())
        service = service_type(repository, clock=lambda: datetime(2026, 1, 1))
        for weeks in (0, 53, True):
            with self.subTest(weeks=weeks), self.assertRaises(ValueError):
                asyncio.run(service.overview(uuid.uuid4(), weeks=weeks))
        with self.assertRaises(ValueError):
            asyncio.run(service.overview(uuid.uuid4(), weeks=1))
        repository.get_overview.assert_not_awaited()

    def test_upcoming_followups_uses_utc_clock_and_returns_safe_paginated_items(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        owner_id = uuid.uuid4()
        now = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)
        followup = SimpleNamespace(
            id=uuid.uuid4(), meeting_id=uuid.uuid4(), subject="Send recap",
            scheduled_at=datetime(2026, 10, 26, tzinfo=timezone.utc), status="scheduled",
            body_html="private body", recipients=["private@example.com"],
        )
        repository = SimpleNamespace(
            get_upcoming_followups=AsyncMock(return_value=([followup], 6))
        )
        result = asyncio.run(
            service_type(repository, clock=lambda: now).upcoming_followups(
                owner_id, page=2, page_size=5
            )
        )
        repository.get_upcoming_followups.assert_awaited_once_with(
            owner_id, as_of=now, offset=5, limit=5
        )
        self.assertEqual((result.pagination.total, result.pagination.total_pages), (6, 2))
        self.assertEqual(result.items[0].subject, "Send recap")
        self.assertNotIn("body_html", result.items[0].model_dump())
        self.assertNotIn("recipients", result.items[0].model_dump())

        empty_repository = SimpleNamespace(
            get_upcoming_followups=AsyncMock(return_value=([], 0))
        )
        empty = asyncio.run(
            service_type(empty_repository, clock=lambda: now).upcoming_followups(owner_id)
        )
        self.assertEqual(empty.items, [])
        self.assertEqual(empty.pagination.total, 0)

    def test_overview_records_preserve_current_categories_and_completion_event_time(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        owner_id = uuid.uuid4()
        meeting_id, task_id = uuid.uuid4(), uuid.uuid4()
        completed_at = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)
        row = dict(id=task_id, meeting_id=meeting_id, meeting_title="Cedar",
                   title="Close launch review", description="Context", processing_status="completed",
                   indexing_status="completed", status="done", suggested_assignee_name="Nora",
                   completed_at=completed_at, created_at=completed_at, participants=[])
        repository = SimpleNamespace(get_overview_records=AsyncMock(return_value=([row], 1)))
        result = asyncio.run(service_type(repository).overview_records(
            owner_id, category="completed_tasks", page=1, page_size=10))
        repository.get_overview_records.assert_awaited_once_with(
            owner_id, category="completed_tasks", offset=0, limit=10)
        self.assertEqual(result.pagination.total, 1)
        self.assertEqual(result.items[0].completed_at, completed_at)
        self.assertEqual(result.items[0].suggested_assignee_name, "Nora")
        self.assertIsNone(result.items[0].assignee_id)

    def test_overview_drawer_categories_normalize_null_participants_and_preserve_lists(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        owner_id, meeting_id = uuid.uuid4(), uuid.uuid4()
        now = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)
        for category in ("meetings", "open_tasks", "completed_tasks", "decisions"):
            for participants in (None, ["Nora"]):
                with self.subTest(category=category, participants=participants):
                    record_id = meeting_id if category == "meetings" else uuid.uuid4()
                    status = "ready" if category == "meetings" else ("done" if category == "completed_tasks" else "open")
                    row = dict(id=record_id, meeting_id=meeting_id, meeting_title="Cedar",
                               title="Cedar" if category == "meetings" else "Review launch",
                               scheduled_at=now, processing_status="completed", indexing_status="completed",
                               status=status, participants=participants, created_at=now,
                               suggested_assignee_name=None if category == "meetings" else "Nora",
                               completed_at=now if category == "completed_tasks" else None)
                    repository = SimpleNamespace(get_overview_records=AsyncMock(return_value=([row], 9)))
                    result = asyncio.run(service_type(repository).overview_records(
                        owner_id, category=category, page=2, page_size=7))
                    repository.get_overview_records.assert_awaited_once_with(
                        owner_id, category=category, offset=7, limit=7)
                    self.assertEqual(result.pagination.model_dump(), {
                        "page": 2, "page_size": 7, "total": 9, "total_pages": 2,
                    })
                    self.assertEqual(result.items[0].participants, participants or [])
                    self.assertEqual(result.items[0].meeting_id, meeting_id)
                    self.assertEqual(result.items[0].title, "Cedar" if category == "meetings" else "Review launch")

    def test_attention_followups_classifies_uncertain_and_confirmed_without_sent_rows(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        from shared.database.models.followup import FollowupStatus as ORMStatus
        owner_id, meeting_id = uuid.uuid4(), uuid.uuid4()
        draft = SimpleNamespace(id=uuid.uuid4(), meeting_id=meeting_id, subject="Review", status=ORMStatus.DRAFT,
                                delivery_attempt=uuid.uuid4(), recipients_confirmed_at=datetime.now(timezone.utc))
        repository = SimpleNamespace(get_attention_followups=AsyncMock(return_value=([(draft, "Cedar")], 1)))
        result = asyncio.run(service_type(repository).attention_followups(owner_id, page=1, page_size=5))
        self.assertEqual(result.pagination.total, 1)
        self.assertTrue(result.items[0].delivery_uncertain)
        self.assertTrue(result.items[0].recipients_confirmed)
        repository.get_attention_followups.assert_awaited_once_with(
            owner_id, offset=0, limit=5, exclude_ids=None)

    def test_upcoming_followup_repository_scopes_owner_status_time_and_page(self):
        _prepare_meeting_imports()
        from app.repositories.analytics_repository import AnalyticsRepository

        owner_id = uuid.uuid4()
        now = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)
        row = SimpleNamespace(id=uuid.uuid4())
        session = SimpleNamespace(execute=AsyncMock(side_effect=[
            _Result(scalar=1), _Result(rows=[row])
        ]))
        result, total = asyncio.run(
            AnalyticsRepository(session).get_upcoming_followups(
                owner_id, as_of=now, offset=5, limit=5
            )
        )
        self.assertEqual((result, total), ([row], 1))
        compiled = [call.args[0].compile() for call in session.execute.await_args_list]
        statements = [statement.string.lower() for statement in compiled]
        for statement, sql in zip(compiled, statements):
            self.assertIn("join meetings", sql)
            self.assertIn("meetings.created_by", sql)
            self.assertIn("followups.status =", sql)
            self.assertIn("followups.scheduled_at >", sql)
            self.assertIn(owner_id, statement.params.values())
            self.assertIn(now, statement.params.values())
            self.assertIn("scheduled", statement.params.values())
        self.assertIn("order by followups.scheduled_at asc, followups.id asc", statements[1])
        self.assertIn("limit", statements[1])
        self.assertIn("offset", statements[1])

    def test_overview_record_queries_are_owner_scoped_bounded_and_use_completion_events(self):
        _prepare_meeting_imports()
        from app.repositories.analytics_repository import AnalyticsRepository
        from shared.database.models.task import TaskStatus as ORMTaskStatus

        owner_id = uuid.uuid4()
        row = dict(id=uuid.uuid4(), meeting_id=uuid.uuid4(), meeting_title="Cedar", title="Done",
                   status=ORMTaskStatus.DONE, completed_at=datetime.now(timezone.utc))
        session = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=1), _Result(rows=[row])]))
        records, total = asyncio.run(AnalyticsRepository(session).get_overview_records(
            owner_id, category="completed_tasks", offset=10, limit=10))
        self.assertEqual((records, total), ([row], 1))
        count_sql, data_sql = [call.args[0].compile() for call in session.execute.await_args_list]
        self.assertIn(owner_id, count_sql.params.values())
        self.assertIn("task_completion_events", data_sql.string.lower())
        self.assertIn("meetings.created_by", data_sql.string.lower())
        self.assertIn("tasks.status", data_sql.string.lower())
        self.assertTrue(any(
            getattr(item, "value", item) == ORMTaskStatus.DONE.value
            for value in data_sql.params.values()
            for item in (value if isinstance(value, (list, tuple)) else [value])
        ))
        self.assertIn("limit", data_sql.string.lower())
        self.assertIn("offset", data_sql.string.lower())

    def test_all_drawer_queries_keep_owner_deletion_and_pagination_filters(self):
        _prepare_meeting_imports()
        from app.repositories.analytics_repository import AnalyticsRepository
        from shared.database.models.task import TaskStatus as ORMTaskStatus

        owner_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        rows_by_category = {
            category: [dict(id=uuid.uuid4(), meeting_id=uuid.uuid4(), meeting_title="Cedar",
                            title=category, created_at=now)]
            for category in ("meetings", "open_tasks", "completed_tasks", "decisions")
        }
        for category, rows in rows_by_category.items():
            with self.subTest(category=category):
                session = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=9), _Result(rows=rows)]))
                asyncio.run(AnalyticsRepository(session).get_overview_records(
                    owner_id, category=category, offset=7, limit=7))
                count_sql, data_sql = [call.args[0].compile() for call in session.execute.await_args_list]
                for statement in (count_sql, data_sql):
                    self.assertIn(owner_id, statement.params.values())
                    self.assertIn("meetings.deleted_at IS NULL", statement.string)
                self.assertIn("LIMIT", data_sql.string)
                self.assertIn("OFFSET", data_sql.string)
                labels = list(session.execute.await_args_list[1].args[0].selected_columns.keys())
                self.assertEqual(len(labels), len(set(labels)))
                self.assertTrue({"id", "meeting_id", "meeting_title", "title", "created_at", "meeting_timezone"}.issubset(labels))
                table = "meetings" if category == "meetings" else "decisions" if category == "decisions" else "tasks"
                self.assertIn(f"{table}.created_at AS created_at", data_sql.string)
                self.assertIn("meetings.timezone_name AS meeting_timezone", data_sql.string)
                if category in ("open_tasks", "completed_tasks"):
                    self.assertTrue({"assignee_participant_name", "suggested_assignee_name", "due_at", "completed_at"}.issubset(labels))
                    self.assertIn("meeting_participants.display_name AS assignee_participant_name", data_sql.string)
                if category == "decisions":
                    self.assertTrue({"context", "participants"}.issubset(labels))

    def test_attention_followup_query_excludes_sent_and_active_ids_and_is_owner_scoped(self):
        _prepare_meeting_imports()
        from app.repositories.analytics_repository import AnalyticsRepository
        from shared.database.models.followup import FollowupStatus as ORMStatus
        owner_id, active_id = uuid.uuid4(), uuid.uuid4()
        session = SimpleNamespace(execute=AsyncMock(side_effect=[_Result(scalar=1), _Result(rows=[])]))
        rows, total = asyncio.run(AnalyticsRepository(session).get_attention_followups(
            owner_id, offset=0, limit=5, exclude_ids=[active_id]))
        self.assertEqual((rows, total), ([], 1))
        count_sql, data_sql = [call.args[0].compile() for call in session.execute.await_args_list]
        self.assertIn(owner_id, count_sql.params.values())
        self.assertTrue(any(active_id in value for value in data_sql.params.values() if isinstance(value, list)))
        self.assertIn("followups.status", data_sql.string.lower())
        statuses = {getattr(value, "value", value) for key, value in data_sql.params.items() if "status" in key.lower()}
        self.assertTrue({ORMStatus.DRAFT.value, ORMStatus.FAILED.value}.issubset(statuses))
        self.assertNotIn(ORMStatus.SENT.value, statuses)

    def test_repository_uses_separate_owner_scoped_aggregates_without_fanout(self):
        _prepare_meeting_imports()
        from app.repositories.analytics_repository import AnalyticsRepository
        from shared.database.models.followup import FollowupStatus as OrmFollowupStatus
        from shared.database.models.meeting import MeetingStatus as OrmMeetingStatus
        from shared.database.models.task import TaskStatus as OrmTaskStatus
        from shared.jobs.lifecycle import JobStatus

        owner_id = uuid.uuid4()
        session = SimpleNamespace(execute=AsyncMock(side_effect=[
            _Result(scalar=2),
            _Result(rows=[(datetime(2026, 10, 12), 1)]),
            _Result(rows=[(OrmTaskStatus.OPEN, 1), (OrmTaskStatus.DONE, 2)]),
            _Result(scalar=0),
            _Result(scalar=3),
            _Result(rows=[(OrmFollowupStatus.SENT, 1)]),
            _Result(rows=[(OrmMeetingStatus.READY, 2)]),
            _Result(rows=[(JobStatus.QUEUED.value, 1)]),
        ]))
        asyncio.run(AnalyticsRepository(session).get_overview(
            owner_id,
            week_start=datetime(2026, 10, 12, tzinfo=timezone.utc),
            week_end=datetime(2026, 10, 19, tzinfo=timezone.utc),
            as_of=datetime(2026, 10, 25, tzinfo=timezone.utc),
        ))

        statements = [call.args[0] for call in session.execute.await_args_list]
        self.assertEqual(len(statements), 8)
        for statement in statements:
            compiled = statement.compile()
            self.assertIn(owner_id, compiled.params.values())
        sql = [str(statement).lower() for statement in statements]
        self.assertIn("timezone", sql[1])
        self.assertIn("join meetings", sql[2])
        self.assertIn("join meetings", sql[3])
        self.assertIn("join meetings", sql[4])
        self.assertIn("join meetings", sql[5])
        self.assertIn("join meetings", sql[7])
        self.assertNotIn("join tasks", sql[0])
        self.assertNotIn("join followups", sql[5])
        self.assertEqual(session.execute.await_count, 8)

    def test_trends_zero_fill_weeks_and_use_deterministic_topic_order(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        now = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)
        repository = SimpleNamespace(
            get_trends=AsyncMock(return_value={
                "weekly_meeting_rows": [(datetime(2026, 10, 12), 2)],
                "decision_rows": [(datetime(2026, 10, 5), 1)],
                "topic_rows": [
                    (datetime(2026, 10, 12), "launch plan", 2),
                    (datetime(2026, 10, 12), "vendor risk", 1),
                ],
            })
        )
        service = service_type(repository, clock=lambda: now)
        result = asyncio.run(service.trends(uuid.uuid4(), weeks=3, topics_per_week=4))

        self.assertEqual(
            [point.week_start.isoformat() for point in result.meeting_frequency],
            ["2026-10-05", "2026-10-12", "2026-10-19"],
        )
        self.assertEqual([point.count for point in result.meeting_frequency], [0, 2, 0])
        self.assertEqual([point.count for point in result.decision_trends], [1, 0, 0])
        self.assertEqual(
            [topic.topic for topic in result.topic_trends[1].topics],
            ["launch plan", "vendor risk"],
        )
        self.assertEqual(repository.get_trends.await_args.kwargs["topics_per_week"], 4)
        self.assertEqual(
            repository.get_trends.await_args.kwargs["week_start"],
            datetime(2026, 10, 5, tzinfo=timezone.utc),
        )

    def test_trends_reject_invalid_week_and_topic_limits_before_repository_call(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        repository = SimpleNamespace(get_trends=AsyncMock())
        service = service_type(repository, clock=lambda: datetime(2026, 10, 25, tzinfo=timezone.utc))
        for kwargs in ({"weeks": 0}, {"weeks": 53}, {"topics_per_week": 0}, {"topics_per_week": 26}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                asyncio.run(service.trends(uuid.uuid4(), **kwargs))
        repository.get_trends.assert_not_awaited()

    def test_trends_queries_are_owner_scoped_and_normalize_latest_summary_topics(self):
        _prepare_meeting_imports()
        from app.repositories.analytics_repository import AnalyticsRepository
        from sqlalchemy.dialects import postgresql

        owner_id = uuid.uuid4()
        session = SimpleNamespace(execute=AsyncMock(side_effect=[
            _Result(rows=[]),
            _Result(rows=[]),
            _Result(rows=[]),
        ]))
        asyncio.run(AnalyticsRepository(session).get_trends(
            owner_id,
            week_start=datetime(2026, 10, 12, tzinfo=timezone.utc),
            week_end=datetime(2026, 10, 19, tzinfo=timezone.utc),
            topics_per_week=7,
        ))
        statements = [call.args[0] for call in session.execute.await_args_list]
        self.assertEqual(len(statements), 3)
        compiled = [statement.compile(dialect=postgresql.dialect()) for statement in statements]
        for statement in compiled:
            self.assertIn(owner_id, statement.params.values())

        meeting_frequency_sql = str(compiled[0]).lower()
        decision_sql = str(compiled[1]).lower()
        topic_sql = str(compiled[2]).lower()
        self.assertIn("meetings.scheduled_at", meeting_frequency_sql)
        self.assertIn("timezone", meeting_frequency_sql)
        self.assertIn("decisions.created_at", decision_sql)
        self.assertIn("timezone", decision_sql)
        self.assertIn("decisions.created_at >=", decision_sql)
        self.assertIn("decisions.created_at <", decision_sql)
        self.assertIn("order by date_trunc", decision_sql)
        self.assertIn("meetings.created_by", topic_sql)
        self.assertIn("summaries.version desc", topic_sql)
        self.assertIn("jsonb_typeof", topic_sql)
        self.assertIn("jsonb_array_elements", topic_sql)
        self.assertIn("#>>", topic_sql)
        self.assertIn("::text[]", topic_sql)
        self.assertIn("regexp_replace", topic_sql)
        self.assertIn("distinct", topic_sql)
        self.assertIn("row_number() over", topic_sql)
        self.assertIn("topic_rank", topic_sql)
        self.assertIn("meetings.scheduled_at", topic_sql)
        self.assertIn("meetings.scheduled_at >=", topic_sql)
        self.assertIn("meetings.scheduled_at <", topic_sql)
        self.assertIn("<=", topic_sql)

    def test_recurring_blockers_build_stable_groups_with_original_provenance(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        owner_id = uuid.uuid4()
        meeting_a, meeting_b = uuid.uuid4(), uuid.uuid4()
        insight_a, insight_b = uuid.uuid4(), uuid.uuid4()
        created = datetime(2026, 10, 1, tzinfo=timezone.utc)
        repository = SimpleNamespace(get_recurring_blockers=AsyncMock(return_value=[{
            "normalized_description": "vendor approval is blocking launch",
            "meeting_count": 2,
            "evidence_count": 3,
            "evidence": [
                (meeting_a, insight_a, "Vendor blocker", " Vendor approval is blocking launch ", created),
                (meeting_a, uuid.uuid4(), "Vendor blocker", "vendor approval is blocking launch", created),
                (meeting_b, insight_b, "Launch blocker", "VENDOR APPROVAL IS BLOCKING LAUNCH", created),
            ],
        }]))
        service = service_type(repository)

        first = asyncio.run(service.recurring_blockers(owner_id))
        second = asyncio.run(service.recurring_blockers(owner_id))

        group = first.recurring_blockers[0]
        self.assertEqual(group.group_id, second.recurring_blockers[0].group_id)
        self.assertEqual(group.description, " Vendor approval is blocking launch ")
        self.assertEqual(group.meeting_count, 2)
        self.assertEqual(group.evidence_count, 3)
        self.assertTrue(group.evidence_truncated is False)
        self.assertEqual({item.meeting_id for item in group.evidence}, {meeting_a, meeting_b})
        self.assertEqual({item.insight_id for item in group.evidence} & {insight_a, insight_b}, {insight_a, insight_b})
        repository.get_recurring_blockers.assert_awaited_with(owner_id)

    def test_recurring_blockers_rejects_repository_group_without_two_visible_meetings(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        meeting = uuid.uuid4()
        repository = SimpleNamespace(get_recurring_blockers=AsyncMock(return_value=[{
            "normalized_description": "same blocker",
            "meeting_count": 2,
            "evidence_count": 2,
            "evidence": [
                (meeting, uuid.uuid4(), "Blocker", "same blocker", datetime.now(timezone.utc)),
                (meeting, uuid.uuid4(), "Blocker", "same blocker", datetime.now(timezone.utc)),
            ],
        }]))
        result = asyncio.run(service_type(repository).recurring_blockers(uuid.uuid4()))
        self.assertEqual(result.recurring_blockers, [])

    def test_recurring_blockers_empty_results_and_evidence_truncation(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        empty_repository = SimpleNamespace(
            get_recurring_blockers=AsyncMock(return_value=[])
        )
        empty = asyncio.run(service_type(empty_repository).recurring_blockers(uuid.uuid4()))
        self.assertEqual(empty.recurring_blockers, [])

        references = [
            (uuid.uuid4(), uuid.uuid4(), "Blocker", "same exact blocker", datetime.now(timezone.utc))
            for _ in range(2)
        ]
        truncated_repository = SimpleNamespace(get_recurring_blockers=AsyncMock(return_value=[{
            "normalized_description": "same exact blocker",
            "meeting_count": 103,
            "evidence_count": 103,
            "evidence": references,
        }]))
        result = asyncio.run(
            service_type(truncated_repository).recurring_blockers(uuid.uuid4())
        )
        self.assertTrue(result.recurring_blockers[0].evidence_truncated)
        self.assertEqual(result.recurring_blockers[0].meeting_count, 103)
        self.assertEqual(len(result.recurring_blockers[0].evidence), 2)

    def test_recurring_blockers_query_uses_exact_blocker_category_owner_and_distinct_meetings(self):
        _prepare_meeting_imports()
        from app.repositories.analytics_repository import AnalyticsRepository
        from shared.schemas.meeting_insight import InsightCategory
        from sqlalchemy.dialects import postgresql

        owner_id = uuid.uuid4()
        created = datetime(2026, 10, 1, tzinfo=timezone.utc)
        session = SimpleNamespace(execute=AsyncMock(side_effect=[
            _Result(rows=[("same persisted blocker", 2, 3)]),
            _Result(rows=[
                ("same persisted blocker", uuid.uuid4(), uuid.uuid4(), "Blocker A", " Same persisted blocker ", created),
                ("same persisted blocker", uuid.uuid4(), uuid.uuid4(), "Blocker B", "SAME PERSISTED BLOCKER", created),
            ]),
        ]))
        result = asyncio.run(AnalyticsRepository(session).get_recurring_blockers(owner_id))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["meeting_count"], 2)
        self.assertEqual(result[0]["evidence_count"], 3)
        self.assertEqual(len(result[0]["evidence"]), 2)

        statements = [call.args[0] for call in session.execute.await_args_list]
        sql = [str(statement.compile(dialect=postgresql.dialect())).lower() for statement in statements]
        params = [statement.compile(dialect=postgresql.dialect()).params for statement in statements]
        self.assertTrue(all(owner_id in statement_params.values() for statement_params in params))
        self.assertTrue(all("meeting_insights.category" in statement for statement in sql))
        self.assertTrue(all("meeting_insights.description" in statement for statement in sql))
        self.assertTrue(all("meeting_insights.meeting_id" in statement for statement in sql))
        self.assertIn(InsightCategory.BLOCKER.value, [
            value for statement_params in params for value in statement_params.values()
        ])
        self.assertIn("count(distinct", sql[0])
        self.assertIn(">=", sql[0])
        self.assertIn("regexp_replace", sql[0])
        self.assertIn("group by owned_blocker_insights.normalized_description", sql[0])
        self.assertIn("normalized_description asc", sql[0])
        self.assertIn("limit", sql[0])
        self.assertIn("row_number() over", sql[1])
        self.assertIn("meeting_evidence_rank", sql[1])
        self.assertIn("evidence_rank", sql[1])
        self.assertIn("<=", sql[1])
        self.assertIn("order by", sql[1])

    def test_completion_migration_is_additive_and_follows_identity_policy(self):
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        from io import StringIO
        from unittest.mock import patch
        config = Config()
        config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
        revision = ScriptDirectory.from_config(config).get_revision("0018_task_completion_events")
        self.assertEqual(revision.down_revision, "0017_participant_identity_policy")
        sql = StringIO()
        operations = Operations(MigrationContext.configure(dialect_name="postgresql", opts={
            "as_sql": True, "output_buffer": sql,
        }))
        with patch.object(revision.module, "op", operations):
            revision.module.upgrade()
        ddl = sql.getvalue()
        self.assertIn("CREATE TABLE task_completion_events", ddl)
        self.assertIn("OLD.status IS DISTINCT FROM NEW.status AND NEW.status = 'done'", ddl)
        self.assertNotIn("updated_at", ddl)
        self.assertNotIn("UPDATE tasks SET", ddl)

    def test_completion_history_has_utc_window_and_only_current_owner(self):
        service = importlib.import_module("app.services.analytics_service").AnalyticsService
        repository = importlib.import_module("app.repositories.analytics_repository").AnalyticsRepository
        session = SimpleNamespace(execute=AsyncMock(return_value=_Result(rows=[
            (datetime(2026, 12, 14), 2)
        ])))
        owner = uuid.uuid4()
        now = datetime(2026, 12, 19, tzinfo=timezone.utc)
        result = asyncio.run(service(repository(session), clock=lambda: now).task_completion_trends(owner))
        self.assertTrue(result.available)
        self.assertEqual([w.count for w in result.weeks], [0] * 11 + [2])
        statement = session.execute.await_args.args[0].compile()
        self.assertIn(owner, statement.params.values())
        self.assertIn("UTC", statement.params.values())
        self.assertIn("meetings.created_by =", statement.string)
        self.assertIn("meetings.deleted_at IS NULL", statement.string)
        self.assertNotIn("updated_at", statement.string)
        self.assertNotIn("tasks.status", statement.string)

    def test_speaker_participation_aggregates_speakers_and_unknown_segments(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        meeting_a, transcript_a = uuid.uuid4(), uuid.uuid4()
        meeting_b, transcript_b = uuid.uuid4(), uuid.uuid4()
        repository = SimpleNamespace(get_speaker_participation=AsyncMock(return_value={
            "total_transcripts": 3,
            "rows": [
                (meeting_a, transcript_a, 5, 2, 2, "Alice", 2),
                (meeting_a, transcript_a, 5, 2, 2, "Bob", 1),
                (meeting_b, transcript_b, 0, 0, 0, None, 0),
            ],
        }))
        service = service_type(repository)
        result = asyncio.run(service.speaker_participation(uuid.uuid4(), meetings_limit=2))
        self.assertEqual(result.total_transcripts, 3)
        self.assertTrue(result.truncated)
        self.assertEqual([meeting.meeting_id for meeting in result.meetings], [meeting_a, meeting_b])
        self.assertEqual(result.meetings[0].segment_count, 5)
        self.assertEqual(result.meetings[0].unknown_speaker_segment_count, 2)
        self.assertEqual(
            [(speaker.speaker, speaker.segment_count) for speaker in result.meetings[0].speakers],
            [("Alice", 2), ("Bob", 1)],
        )
        self.assertEqual(result.meetings[1].segment_count, 0)
        self.assertEqual(result.meetings[1].speakers, [])
        self.assertFalse(result.meetings[1].speakers_truncated)
        self.assertEqual(
            repository.get_speaker_participation.await_args.kwargs,
            {"meetings_limit": 2},
        )

    def test_speaker_participation_rejects_invalid_limit_before_query(self):
        service_type = importlib.import_module("app.services.analytics_service").AnalyticsService
        repository = SimpleNamespace(get_speaker_participation=AsyncMock())
        service = service_type(repository)
        for limit in (0, 101, True):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                asyncio.run(service.speaker_participation(uuid.uuid4(), meetings_limit=limit))
        repository.get_speaker_participation.assert_not_awaited()

    def test_speaker_participation_query_is_owner_scoped_deduplicates_and_bounds_results(self):
        _prepare_meeting_imports()
        from app.repositories.analytics_repository import AnalyticsRepository
        from sqlalchemy.dialects import postgresql

        owner_id = uuid.uuid4()
        session = SimpleNamespace(execute=AsyncMock(return_value=_Result(rows=[])))
        result = asyncio.run(
            AnalyticsRepository(session).get_speaker_participation(
                owner_id, meetings_limit=7
            )
        )
        self.assertEqual(result, {"total_transcripts": 0, "rows": []})
        statement = session.execute.await_args.args[0]
        compiled = statement.compile(dialect=postgresql.dialect())
        sql = str(compiled).lower()
        self.assertIn(owner_id, compiled.params.values())
        self.assertIn("meetings.created_by", sql)
        self.assertIn("join transcripts", sql)
        self.assertIn("jsonb_array_elements", sql)
        self.assertIn("with ordinality", sql)
        self.assertIn("row_number() over", sql)
        self.assertIn("duplicate_rank", sql)
        self.assertIn("speaker_rank", sql)
        self.assertTrue(
            any("unknown" in str(value).lower() for value in compiled.params.values())
        )
        self.assertIn("limit", sql)
        self.assertIn("transcripts.segments", sql)


if __name__ == "__main__":
    unittest.main()
