"""Unit tests for meeting-result domain services."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _load_domain_services():
    for key in list(sys.modules):
        if key == "app" or key.startswith("app."):
            del sys.modules[key]
    while str(MEETING_ROOT) in sys.path:
        sys.path.remove(str(MEETING_ROOT))
    sys.path.insert(0, str(MEETING_ROOT))

    modules = [
        importlib.import_module(f"app.services.{module_name}")
        for module_name in (
            "summary_service",
            "task_service",
            "decision_service",
            "followup_service",
        )
    ]
    return tuple(
        getattr(module, class_name)
        for module, class_name in zip(
            modules,
            ("SummaryService", "TaskService", "DecisionService", "FollowUpService"),
        )
    )


class _ConstraintViolation:
    constraint_name = "uq_summaries_meeting_version"


class MeetingDomainServiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        (
            self.SummaryService,
            self.TaskService,
            self.DecisionService,
            self.FollowUpService,
        ) = _load_domain_services()

        from app.repositories.decision_repository import DecisionRepository
        from app.repositories.followup_repository import FollowupRepository
        from app.repositories.summary_repository import SummaryRepository
        from app.repositories.task_repository import TaskRepository
        from app.services.meeting_service import MeetingService
        from shared.database.models.decision import Decision
        from shared.database.models.followup import Followup, FollowupStatus
        from shared.database.models.meeting import Meeting
        from shared.database.models.summary import Summary
        from shared.database.models.task import Task, TaskStatus
        from shared.exceptions.common import (
            ConflictError,
            ForbiddenError,
            NotFoundError,
        )
        from shared.exceptions.common import ValidationError as AppValidationError
        from shared.schemas.decision import DecisionBase
        from shared.schemas.followup import (
            FollowupBase,
            FollowupStatus as SchemaFollowupStatus,
            FollowupUpdate,
        )
        from shared.schemas.summary import SummaryBase
        from shared.schemas.task import TaskBase, TaskStatus as SchemaTaskStatus
        from shared.schemas.task import TaskUpdate

        self.MeetingService = MeetingService
        self.Summary = Summary
        self.Task = Task
        self.TaskStatus = TaskStatus
        self.Decision = Decision
        self.Followup = Followup
        self.FollowupStatus = FollowupStatus
        self.Meeting = Meeting
        self.ConflictError = ConflictError
        self.ForbiddenError = ForbiddenError
        self.NotFoundError = NotFoundError
        self.AppValidationError = AppValidationError
        self.SummaryBase = SummaryBase
        self.TaskBase = TaskBase
        self.SchemaTaskStatus = SchemaTaskStatus
        self.TaskUpdate = TaskUpdate
        self.DecisionBase = DecisionBase
        self.FollowupBase = FollowupBase
        self.SchemaFollowupStatus = SchemaFollowupStatus
        self.FollowupUpdate = FollowupUpdate

        self.session = MagicMock(spec=AsyncSession)
        self.session.commit = AsyncMock()
        self.summary_repository = MagicMock(spec=SummaryRepository)
        self.task_repository = MagicMock(spec=TaskRepository)
        self.decision_repository = MagicMock(spec=DecisionRepository)
        self.followup_repository = MagicMock(spec=FollowupRepository)
        self.meeting_service = MagicMock(spec=MeetingService)
        self.meeting = self._meeting()
        self.meeting_service.require_owned_meeting = AsyncMock(
            return_value=self.meeting
        )

        self.summary_service = self.SummaryService(
            self.session, self.summary_repository, self.meeting_service
        )
        self.task_service = self.TaskService(
            self.session, self.task_repository, self.meeting_service
        )
        self.decision_service = self.DecisionService(
            self.session, self.decision_repository, self.meeting_service
        )
        self.followup_service = self.FollowUpService(
            self.session, self.followup_repository, self.meeting_service
        )
        self.user_id = uuid.uuid4()
        self.now = datetime.now(timezone.utc)

    def _meeting(self, *, owner_id: uuid.UUID | None = None) -> object:
        return self.Meeting(
            id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            created_by=owner_id or uuid.uuid4(),
            title="Planning",
            participants=[],
        )

    def _summary(self, meeting_id: uuid.UUID | None = None, *, version: int = 1) -> object:
        return self.Summary(
            id=uuid.uuid4(),
            meeting_id=meeting_id or self.meeting.id,
            content="Decisions and next steps.",
            key_topics=["planning"],
            model_provider="provider",
            model_name="model",
            version=version,
            created_at=self.now,
        )

    def _task(self, meeting_id: uuid.UUID | None = None) -> object:
        return self.Task(
            id=uuid.uuid4(),
            meeting_id=meeting_id or self.meeting.id,
            title="Send notes",
            description="Email the recap",
            assignee_id=None,
            due_at=None,
            status=self.TaskStatus.OPEN,
            version=1,
            created_at=self.now,
            updated_at=self.now,
        )

    def _decision(self, meeting_id: uuid.UUID | None = None) -> object:
        return self.Decision(
            id=uuid.uuid4(),
            meeting_id=meeting_id or self.meeting.id,
            statement="Ship the release",
            context="After QA",
            participants=["Alex"],
            created_at=self.now,
        )

    def _followup(self, meeting_id: uuid.UUID | None = None) -> object:
        return self.Followup(
            id=uuid.uuid4(),
            meeting_id=meeting_id or self.meeting.id,
            subject="Meeting recap",
            body_html="<p>Recap</p>",
            recipients=["alex@example.com"],
            status=self.FollowupStatus.DRAFT,
            scheduled_at=None,
            sent_at=None,
            created_at=self.now,
        )

    def test_partial_recovery_locks_and_registers_only_failed_operations(self):
        from types import SimpleNamespace
        transcript = SimpleNamespace(id=uuid.uuid4())
        ops = ["summary", "tasks", "follow_ups"]
        source = SimpleNamespace(job_id=uuid.uuid4(), meeting_id=self.meeting.id, status="partial",
            transcript_id=transcript.id, requested_operations=ops, result={
                "meeting_id": str(self.meeting.id), "transcript_id": str(transcript.id),
                "requested_operations": ops, "results": [
                    {"operation": op, "status": "failed" if op == "follow_ups" else "completed", "error":{"code":"malformed_output"}} for op in ops
                ]})
        meetings = AsyncMock()
        meetings.latest_processing_job.return_value = source
        transcripts = AsyncMock()
        transcripts.get_by_meeting_id.return_value = transcript
        service = self.MeetingService(self.session, meetings, transcripts)
        service.require_owned_meeting = self.meeting_service.require_owned_meeting
        service._organization_authorization = AsyncMock()
        recover = lambda: service.recover_processing(str(self.meeting.id), self.user_id, source.job_id)
        asyncio.run(recover())
        service.require_owned_meeting.assert_awaited_once_with(str(self.meeting.id), self.user_id, for_update=True)
        job, event = (call.args[0] for call in self.session.add.call_args_list)
        self.assertEqual(job.requested_operations, ["follow_ups"])
        self.assertEqual(event.payload["requested_operations"], job.requested_operations)
        self.assertEqual(event.processing_job_id, job.job_id)
        self.assertNotEqual(source.job_id, job.job_id)
        self.assertEqual(source.status, "partial")
        meetings.latest_processing_job.return_value = job
        with self.assertRaises(self.ConflictError):
            asyncio.run(recover())
        meetings.latest_processing_job.return_value = source
        transcript.id = uuid.uuid4()
        with self.assertRaises(self.ConflictError):
            asyncio.run(recover())
        self.assertEqual(self.session.add.call_count, 2)

    def test_recovery_never_retries_rejected_jobs(self):
        from types import SimpleNamespace
        job = SimpleNamespace(status="failed", result=None, failure_category="security",
                              requested_operations=["follow_ups"])
        self.assertEqual(self.MeetingService.failed_operations(job), [])
        job.failure_category = "application_processing"
        self.assertEqual(self.MeetingService.failed_operations(job), [])

    def test_rejected_delivery_is_closed_without_a_sent_timestamp(self):
        from shared.schemas.followup import DeliveryReceipt
        draft = self._followup()
        draft.delivery_attempt = uuid.uuid4()
        self.followup_repository.get_by_id.return_value = draft
        result = asyncio.run(self.followup_service.confirm_delivery(
            draft.meeting_id, draft.id, self.user_id, draft.delivery_attempt, DeliveryReceipt(rejected=True)
        ))
        self.assertEqual(result.status.value, "failed")
        self.assertIsNone(result.sent_at)
        self.assertFalse(result.delivery_uncertain)

    def test_delivery_claim_blocks_duplicate_and_requires_matching_receipt(self):
        from shared.schemas.followup import ReviewedMessage, DeliveryReceipt
        draft = self._followup()
        self.followup_repository.get_by_id.return_value = draft
        message = ReviewedMessage(recipients=["owner@example.com"], subject="Test", body="<unsafe>", confirmed=True)
        args = (draft.meeting_id, draft.id, self.user_id)
        attempt = asyncio.run(self.followup_service.claim_delivery(*args, message))
        self.assertEqual(draft.recipients, ["owner@example.com"])
        self.assertNotIn("<unsafe>", draft.body_html)
        self.assertIsNone(draft.sent_at)
        with self.assertRaises(self.ConflictError):
            asyncio.run(self.followup_service.claim_delivery(*args, message))
        receipt = DeliveryReceipt(message_id="receipt-id")
        with self.assertRaises(self.NotFoundError):
            asyncio.run(self.followup_service.confirm_delivery(*args, uuid.uuid4(), receipt))
        result = asyncio.run(self.followup_service.confirm_delivery(*args, uuid.UUID(attempt["attempt"]), receipt))
        self.assertEqual(result.status.value, "sent")
        self.assertFalse(result.delivery_uncertain)
        self.assertIsNotNone(result.sent_at)
        with self.assertRaises(self.ConflictError):
            asyncio.run(self.followup_service.update_followup(str(draft.id), self.FollowupUpdate(subject="changed"), self.user_id))

    def _assert_no_commit(self) -> None:
        self.session.commit.assert_not_awaited()

    def test_summary_creation_uses_authoritative_meeting_and_commits_once(self) -> None:
        summary = self._summary(version=2)
        self.summary_repository.create.return_value = summary
        payload = self.SummaryBase(
            meeting_id=str(uuid.uuid4()),
            content=summary.content,
            key_topics=summary.key_topics,
            model_provider=summary.model_provider,
            model_name=summary.model_name,
        )

        result = asyncio.run(
            self.summary_service.create_summary(payload, self.user_id, version=2)
        )

        submitted = self.summary_repository.create.await_args.args[0]
        self.assertEqual(submitted.meeting_id, self.meeting.id)
        self.assertEqual(submitted.version, 2)
        self.assertEqual(result.version, 2)
        self.meeting_service.require_owned_meeting.assert_awaited_once_with(
            payload.meeting_id, self.user_id
        )
        self.session.commit.assert_awaited_once()

    def test_summary_rejects_nonpositive_version_without_writes(self) -> None:
        payload = self.SummaryBase(meeting_id=str(self.meeting.id), content="Summary")

        with self.assertRaises(self.AppValidationError):
            asyncio.run(self.summary_service.create_summary(payload, self.user_id, version=0))

        self.summary_repository.create.assert_not_awaited()
        self._assert_no_commit()

    def test_duplicate_summary_version_maps_to_conflict_without_commit(self) -> None:
        payload = self.SummaryBase(meeting_id=str(self.meeting.id), content="Summary")
        self.summary_repository.create.side_effect = IntegrityError(
            "insert summaries", {}, _ConstraintViolation()
        )

        with self.assertRaises(self.ConflictError):
            asyncio.run(self.summary_service.create_summary(payload, self.user_id, version=1))

        self._assert_no_commit()

    def test_summary_get_list_and_latest_are_meeting_owned(self) -> None:
        summary = self._summary(version=3)
        self.summary_repository.get_by_id.return_value = summary
        self.summary_repository.list_by_meeting_id.return_value = [summary]
        self.summary_repository.get_latest_by_meeting_id.return_value = summary

        found = asyncio.run(self.summary_service.get_summary(str(summary.id), self.user_id))
        rows = asyncio.run(
            self.summary_service.list_summaries(str(self.meeting.id), self.user_id)
        )
        latest = asyncio.run(
            self.summary_service.get_latest_summary(str(self.meeting.id), self.user_id)
        )

        self.assertEqual(found.id, str(summary.id))
        self.assertEqual([row.version for row in rows], [3])
        self.assertEqual(latest.version, 3)
        self.summary_repository.list_by_meeting_id.assert_awaited_once_with(self.meeting.id)
        self.summary_repository.get_latest_by_meeting_id.assert_awaited_once_with(
            self.meeting.id
        )
        self._assert_no_commit()

    def test_summary_missing_resources_do_not_commit(self) -> None:
        self.summary_repository.get_by_id.return_value = None
        with self.assertRaises(self.NotFoundError):
            asyncio.run(self.summary_service.get_summary(str(uuid.uuid4()), self.user_id))

        self.summary_repository.get_by_id.return_value = self._summary()
        self.summary_repository.get_latest_by_meeting_id.return_value = None
        with self.assertRaises(self.NotFoundError):
            asyncio.run(
                self.summary_service.get_latest_summary(str(self.meeting.id), self.user_id)
            )
        self._assert_no_commit()

    def test_task_creation_maps_optional_assignee_and_commits_once(self) -> None:
        from app.services.participant_identity import AssigneeEligibility
        from shared.database.models.organization_membership import OrganizationRole

        membership = MagicMock()
        membership.get_role = AsyncMock(return_value=OrganizationRole.MEMBER)
        self.task_service = self.TaskService(
            self.session,
            self.task_repository,
            self.meeting_service,
            AssigneeEligibility(membership),
        )
        assignee_id = uuid.uuid4()
        task = self._task()
        task.assignee_id = assignee_id
        self.task_repository.create.return_value = task
        payload = self.TaskBase(
            meeting_id=str(uuid.uuid4()),
            title="Send notes",
            assignee_id=str(assignee_id),
        )

        result = asyncio.run(self.task_service.create_task(payload, self.user_id))

        submitted = self.task_repository.create.await_args.args[0]
        self.assertEqual(submitted.meeting_id, self.meeting.id)
        self.assertEqual(submitted.assignee_id, assignee_id)
        self.assertEqual(result.assignee_id, str(assignee_id))
        membership.get_role.assert_awaited_once_with(
            self.meeting.organization_id, assignee_id
        )
        self.session.commit.assert_awaited_once()

    def test_task_creation_rejects_invalid_assignee_without_commit(self) -> None:
        payload = self.TaskBase(
            meeting_id=str(self.meeting.id), title="Send notes", assignee_id="invalid"
        )

        with self.assertRaises(self.AppValidationError):
            asyncio.run(self.task_service.create_task(payload, self.user_id))

        self.task_repository.create.assert_not_awaited()
        self._assert_no_commit()

    def test_task_get_and_list_are_meeting_owned_and_status_filtered(self) -> None:
        task = self._task()
        task.status = self.TaskStatus.DONE
        self.task_repository.get_by_id.return_value = task
        self.task_repository.list_by_meeting_id.return_value = [task]

        found = asyncio.run(self.task_service.get_task(str(task.id), self.user_id))
        rows = asyncio.run(
            self.task_service.list_tasks(
                str(self.meeting.id), self.user_id, status=self.SchemaTaskStatus.DONE
            )
        )

        self.assertEqual(found.status, self.SchemaTaskStatus.DONE)
        self.assertEqual([row.id for row in rows], [str(task.id)])
        self.task_repository.list_by_meeting_id.assert_awaited_once_with(
            self.meeting.id, status=self.TaskStatus.DONE
        )
        self._assert_no_commit()

    def test_task_update_applies_partial_fields_and_commits_once(self) -> None:
        task = self._task()
        self.task_repository.get_by_id.return_value = task
        self.task_repository.update.return_value = task
        payload = self.TaskUpdate(status="done", description=None, due_at=None, expected_version=1)

        result = asyncio.run(
            self.task_service.update_task(str(task.id), payload, self.user_id)
        )

        self.assertEqual(task.status, self.TaskStatus.DONE)
        self.assertIsNone(task.description)
        self.assertIsNone(task.due_at)
        self.task_repository.update.assert_awaited_once_with(task)
        self.assertEqual(result.status, self.SchemaTaskStatus.DONE)
        self.session.commit.assert_awaited_once()

    def test_task_invalid_status_and_missing_update_do_not_commit(self) -> None:
        with self.assertRaises(PydanticValidationError):
            self.TaskUpdate(status="unknown")
        with self.assertRaises(PydanticValidationError):
            self.TaskUpdate(title=None)
        self.task_repository.get_by_id.return_value = None
        with self.assertRaises(self.NotFoundError):
            asyncio.run(
                self.task_service.update_task(
                    str(uuid.uuid4()), self.TaskUpdate(title="Updated", expected_version=1), self.user_id
                )
            )
        self.task_repository.update.assert_not_awaited()
        self._assert_no_commit()

    def test_task_invalid_status_filter_does_not_query_or_commit(self) -> None:
        with self.assertRaises(self.AppValidationError):
            asyncio.run(
                self.task_service.list_tasks(
                    str(self.meeting.id), self.user_id, status="unknown"
                )
            )

        self.task_repository.list_by_meeting_id.assert_not_awaited()
        self._assert_no_commit()

    def test_decision_create_get_and_list_commit_only_on_create(self) -> None:
        decision = self._decision()
        self.decision_repository.create.return_value = decision
        payload = self.DecisionBase(
            meeting_id=str(uuid.uuid4()),
            statement=decision.statement,
            context=decision.context,
            participants=decision.participants,
        )

        created = asyncio.run(self.decision_service.create_decision(payload, self.user_id))
        self.assertEqual(created.id, str(decision.id))
        self.session.commit.assert_awaited_once()

        self.session.commit.reset_mock()
        self.decision_repository.get_by_id.return_value = decision
        self.decision_repository.list_by_meeting_id.return_value = [decision]
        found = asyncio.run(
            self.decision_service.get_decision(str(decision.id), self.user_id)
        )
        rows = asyncio.run(
            self.decision_service.list_decisions(str(self.meeting.id), self.user_id)
        )
        self.assertEqual(found.statement, decision.statement)
        self.assertEqual(len(rows), 1)
        self._assert_no_commit()

    def test_decision_missing_record_does_not_commit(self) -> None:
        self.decision_repository.get_by_id.return_value = None

        with self.assertRaises(self.NotFoundError):
            asyncio.run(
                self.decision_service.get_decision(str(uuid.uuid4()), self.user_id)
            )

        self._assert_no_commit()

    def test_followup_create_get_and_list(self) -> None:
        followup = self._followup()
        self.followup_repository.create.return_value = followup
        payload = self.FollowupBase(
            meeting_id=str(uuid.uuid4()),
            subject=followup.subject,
            body_html=followup.body_html,
            recipients=followup.recipients,
        )

        created = asyncio.run(self.followup_service.create_followup(payload, self.user_id))
        submitted = self.followup_repository.create.await_args.args[0]
        self.assertEqual(submitted.meeting_id, self.meeting.id)
        self.assertEqual(created.status, self.SchemaFollowupStatus.DRAFT)
        self.session.commit.assert_awaited_once()

        self.session.commit.reset_mock()
        self.followup_repository.get_by_id.return_value = followup
        self.followup_repository.list_by_meeting_id.return_value = [followup]
        found = asyncio.run(
            self.followup_service.get_followup(str(followup.id), self.user_id)
        )
        rows = asyncio.run(
            self.followup_service.list_followups(
                str(self.meeting.id), self.user_id, status=self.SchemaFollowupStatus.DRAFT
            )
        )
        self.assertEqual(found.id, str(followup.id))
        self.assertEqual(len(rows), 1)
        self.followup_repository.list_by_meeting_id.assert_awaited_once_with(
            self.meeting.id, status=self.FollowupStatus.DRAFT
        )
        self._assert_no_commit()

    def test_followup_update_and_invalid_status(self) -> None:
        followup = self._followup()
        self.followup_repository.get_by_id.return_value = followup
        self.followup_repository.update.return_value = followup

        result = asyncio.run(
            self.followup_service.update_followup(
                str(followup.id),
                self.FollowupUpdate(subject="Updated recap", status="draft"),
                self.user_id,
            )
        )

        self.assertEqual(followup.subject, "Updated recap")
        self.assertEqual(followup.status, self.FollowupStatus.DRAFT)
        self.assertEqual(result.status, self.SchemaFollowupStatus.DRAFT)
        self.followup_repository.update.assert_awaited_once_with(followup)
        self.session.commit.assert_awaited_once()

        self.session.commit.reset_mock()
        # Drafts are review-only: no delivery state without a send workflow.
        with self.assertRaises(self.AppValidationError):
            asyncio.run(
                self.followup_service.update_followup(
                    str(followup.id),
                    self.FollowupUpdate(status="sent"),
                    self.user_id,
                )
            )
        self.assertEqual(followup.status, self.FollowupStatus.DRAFT)
        self._assert_no_commit()
        with self.assertRaises(PydanticValidationError):
            self.FollowupUpdate(status="unknown")
        with self.assertRaises(PydanticValidationError):
            self.FollowupUpdate(subject=None)
        with self.assertRaises(self.AppValidationError):
            asyncio.run(
                self.followup_service.list_followups(
                    str(self.meeting.id), self.user_id, status="unknown"
                )
            )
        self.followup_repository.list_by_meeting_id.assert_not_awaited()
        self._assert_no_commit()

    def test_followup_missing_record_does_not_commit(self) -> None:
        self.followup_repository.get_by_id.return_value = None

        with self.assertRaises(self.NotFoundError):
            asyncio.run(
                self.followup_service.get_followup(str(uuid.uuid4()), self.user_id)
            )

        self.followup_repository.update.assert_not_awaited()
        self._assert_no_commit()

    def test_foreign_meeting_owner_cannot_create_any_result(self) -> None:
        payloads_and_repositories = (
            (
                self.summary_service,
                "create_summary",
                self.SummaryBase(meeting_id=str(uuid.uuid4()), content="Summary"),
                self.summary_repository,
            ),
            (
                self.task_service,
                "create_task",
                self.TaskBase(meeting_id=str(uuid.uuid4()), title="Task"),
                self.task_repository,
            ),
            (
                self.decision_service,
                "create_decision",
                self.DecisionBase(meeting_id=str(uuid.uuid4()), statement="Decision"),
                self.decision_repository,
            ),
            (
                self.followup_service,
                "create_followup",
                self.FollowupBase(
                    meeting_id=str(uuid.uuid4()),
                    subject="Recap",
                    body_html="<p>Recap</p>",
                    recipients=["owner@example.com"],
                ),
                self.followup_repository,
            ),
        )
        for service, method_name, payload, repository in payloads_and_repositories:
            with self.subTest(service=type(service).__name__):
                self.meeting_service.require_owned_meeting.reset_mock()
                meeting_repository = MagicMock()
                meeting_repository.get_by_id = AsyncMock(
                    return_value=self._meeting(owner_id=uuid.uuid4())
                )
                service._meeting_service = self.MeetingService(
                    self.session, meeting_repository, MagicMock()
                )
                with self.assertRaises(self.ForbiddenError):
                    asyncio.run(getattr(service, method_name)(payload, self.user_id))
                repository.create.assert_not_awaited()
                self._assert_no_commit()
                service._meeting_service = self.meeting_service

    def test_foreign_meeting_owner_cannot_get_list_or_update_results(self) -> None:
        owner_id = uuid.uuid4()
        foreign_meeting = self._meeting(owner_id=owner_id)
        meeting_repository = MagicMock()
        meeting_repository.get_by_id = AsyncMock(return_value=foreign_meeting)
        real_meeting_service = self.MeetingService(
            self.session, meeting_repository, MagicMock()
        )

        summary = self._summary(foreign_meeting.id)
        task = self._task(foreign_meeting.id)
        decision = self._decision(foreign_meeting.id)
        followup = self._followup(foreign_meeting.id)
        child_reads = (
            (self.summary_service, self.summary_repository, summary, "get_summary"),
            (self.task_service, self.task_repository, task, "get_task"),
            (self.decision_service, self.decision_repository, decision, "get_decision"),
            (self.followup_service, self.followup_repository, followup, "get_followup"),
        )
        for service, repository, entity, method_name in child_reads:
            with self.subTest(operation=method_name):
                service._meeting_service = real_meeting_service
                repository.get_by_id.return_value = entity
                with self.assertRaises(self.ForbiddenError):
                    asyncio.run(getattr(service, method_name)(str(entity.id), self.user_id))

        child_lists = (
            (self.summary_service, self.summary_repository, "list_summaries"),
            (self.task_service, self.task_repository, "list_tasks"),
            (self.decision_service, self.decision_repository, "list_decisions"),
            (self.followup_service, self.followup_repository, "list_followups"),
        )
        for service, repository, method_name in child_lists:
            with self.subTest(operation=method_name):
                service._meeting_service = real_meeting_service
                with self.assertRaises(self.ForbiddenError):
                    asyncio.run(
                        getattr(service, method_name)(
                            str(foreign_meeting.id), self.user_id
                        )
                    )
                repository.list_by_meeting_id.assert_not_awaited()

        for service, repository, entity, payload, method_name in (
            (
                self.task_service,
                self.task_repository,
                task,
                self.TaskUpdate(title="Changed", expected_version=1),
                "update_task",
            ),
            (
                self.followup_service,
                self.followup_repository,
                followup,
                self.FollowupUpdate(subject="Changed"),
                "update_followup",
            ),
        ):
            with self.subTest(operation=method_name):
                service._meeting_service = real_meeting_service
                repository.get_by_id.return_value = entity
                with self.assertRaises(self.ForbiddenError):
                    asyncio.run(
                        getattr(service, method_name)(
                            str(entity.id), payload, self.user_id
                        )
                    )
                repository.update.assert_not_awaited()

        self._assert_no_commit()

    def test_failure_before_successful_write_never_commits(self) -> None:
        payload = self.SummaryBase(meeting_id=str(self.meeting.id), content="Summary")
        self.summary_repository.create.side_effect = RuntimeError("persistence failed")

        with self.assertRaisesRegex(RuntimeError, "persistence failed"):
            asyncio.run(self.summary_service.create_summary(payload, self.user_id))

        self._assert_no_commit()


if __name__ == "__main__":
    unittest.main()
