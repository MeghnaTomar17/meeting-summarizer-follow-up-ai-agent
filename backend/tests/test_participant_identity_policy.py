"""Participant identity and follow-up recipient policy tests (execution Phase 3).

Approved rule: transcript names, meeting participants and AI output are never
resolved into user identities. Task assignees are set only by the meeting
owner, and only to a current member of the meeting's organization. Follow-up
recipients are confirmed only by the meeting owner; model suggestions are
stored separately and drafts stay review-only.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import io
import sys
import unittest
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from alembic.migration import MigrationContext
from alembic.operations import Operations
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.ext.asyncio import AsyncSession

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
AI_ROOT = BACKEND_ROOT / "ai-service"
GATEWAY_ROOT = BACKEND_ROOT / "gateway-service"
SERVICE_ROOTS = ("gateway-service", "meeting-service", "ai-service", "search-service")
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

MEETING_ID = uuid.UUID("30000000-0000-0000-0000-000000000003")
TRANSCRIPT_ID = uuid.UUID("40000000-0000-0000-0000-000000000004")


def _activate(service_root: Path) -> None:
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    for service in SERVICE_ROOTS:
        root = str(BACKEND_ROOT / service)
        while root in sys.path:
            sys.path.remove(root)
    sys.path[:0] = [str(service_root), str(BACKEND_ROOT)]


def _run(coroutine):
    return asyncio.run(coroutine)


class SharedSchemaPolicyTests(unittest.TestCase):
    def test_suggested_recipient_requires_name_or_email_and_rejects_blank_name(self):
        from shared.schemas.followup import SuggestedRecipient

        self.assertEqual(SuggestedRecipient(name="Ravi").email, None)
        self.assertEqual(
            str(SuggestedRecipient(email="ravi@example.com").email), "ravi@example.com"
        )
        for invalid in ({}, {"name": "   "}, {"email": "not-an-address"}):
            with self.subTest(invalid=invalid), self.assertRaises(PydanticValidationError):
                SuggestedRecipient(**invalid)

    def test_clients_cannot_supply_suggestions_or_confirmation_timestamps(self):
        from shared.schemas.followup import FollowupCreate, FollowupUpdate
        from shared.schemas.task import TaskCreate, TaskUpdate

        attempts = (
            (TaskCreate, {"title": "T", "suggested_assignee_name": "Ravi"}),
            (TaskUpdate, {"suggested_assignee_name": "Ravi"}),
            (
                FollowupCreate,
                {
                    "subject": "S",
                    "body_html": "<p>B</p>",
                    "recipients": [],
                    "suggested_recipients": [{"name": "Ravi"}],
                },
            ),
            (FollowupUpdate, {"recipients_confirmed_at": "2026-12-01T00:00:00Z"}),
        )
        for schema, payload in attempts:
            with self.subTest(schema=schema.__name__), self.assertRaises(
                PydanticValidationError
            ):
                schema(**payload)

    def test_suggested_assignee_name_is_bounded(self):
        from shared.schemas.task import TaskBase

        with self.assertRaises(PydanticValidationError):
            TaskBase(meeting_id=str(MEETING_ID), title="T", suggested_assignee_name="x" * 201)


class AIMappingPolicyTests(unittest.TestCase):
    def setUp(self):
        _activate(AI_ROOT)
        self.mapping = importlib.import_module("app.domain_mapping")
        self.task_agent = importlib.import_module("agents.task_agent")
        self.followup_agent = importlib.import_module("agents.followup_agent")

    def test_task_assignee_name_is_kept_only_as_unverified_suggestion(self):
        output = self.task_agent.TaskAgentOutput(
            tasks=[
                self.task_agent.TaskCandidate(
                    title="Send plan", assignee_name="Ravi", due_date=date(2026, 12, 18)
                ),
                self.task_agent.TaskCandidate(title="Book room"),
            ]
        )
        tasks = self.mapping.map_task_output(
            output, meeting_id=MEETING_ID, timezone_name="Asia/Kolkata"
        )
        self.assertEqual(
            [(task.assignee_id, task.suggested_assignee_name) for task in tasks],
            [(None, "Ravi"), (None, None)],
        )

    def test_model_recipients_are_suggestions_and_never_confirmed(self):
        recipient = self.followup_agent.FollowUpRecipient
        output = self.followup_agent.FollowUpAgentOutput(
            followups=[
                self.followup_agent.FollowUpDraft(
                    subject="Plan",
                    body_html="<p>Plan</p>",
                    recipients=[
                        recipient(name="Ravi", email="ravi@example.com"),
                        recipient(name="Partner team"),
                        recipient(email="ops@example.com"),
                    ],
                )
            ]
        )
        draft = self.mapping.map_followup_output(output, meeting_id=MEETING_ID)[0]
        self.assertEqual(draft.recipients, [])
        self.assertEqual(
            [
                (item.name, str(item.email) if item.email else None)
                for item in draft.suggested_recipients
            ],
            [
                ("Ravi", "ravi@example.com"),
                ("Partner team", None),
                (None, "ops@example.com"),
            ],
        )


class _Session:
    def __init__(self):
        self.added = []

    def add(self, value):
        self.added.append(value)

    async def flush(self):
        return None


class ProcessingResultPersistencePolicyTests(unittest.TestCase):
    def setUp(self):
        _activate(MEETING_ROOT)
        self.module = importlib.import_module("app.services.processing_result_persistence")
        self.job = SimpleNamespace(
            meeting_id=MEETING_ID,
            transcript_id=TRANSCRIPT_ID,
            requested_operations=["tasks", "follow_ups"],
        )

    def _result(self, task_item, followup_item):
        return {
            "meeting_id": str(MEETING_ID),
            "transcript_id": str(TRANSCRIPT_ID),
            "requested_operations": ["tasks", "follow_ups"],
            "results": [
                {"operation": "tasks", "status": "completed", "output": {"items": [task_item]}},
                {
                    "operation": "follow_ups",
                    "status": "completed",
                    "output": {"items": [followup_item]},
                },
            ],
        }

    def test_ai_supplied_identity_is_ignored_and_suggestions_are_preserved(self):
        forged_user = str(uuid.uuid4())
        session = _Session()
        _run(
            self.module.persist_processing_result(
                session,
                self.job,
                self._result(
                    {
                        "meeting_id": str(MEETING_ID),
                        "title": "Send plan",
                        "assignee_id": forged_user,
                        "suggested_assignee_name": "Ravi",
                    },
                    {
                        "meeting_id": str(MEETING_ID),
                        "subject": "Plan",
                        "body_html": "<p>Plan</p>",
                        # Pre-policy results carried model addresses here.
                        "recipients": ["ravi@example.com", "legacy@example.com"],
                        "suggested_recipients": [
                            {"name": "Ravi", "email": "ravi@example.com"},
                            {"name": "Partner team", "email": None},
                        ],
                    },
                ),
            )
        )
        task, followup = session.added
        self.assertIsNone(task.assignee_id)
        self.assertEqual(task.suggested_assignee_name, "Ravi")
        self.assertEqual(followup.recipients, [])
        self.assertIsNone(followup.recipients_confirmed_at)
        self.assertEqual(
            followup.suggested_recipients,
            [
                {"name": "Ravi", "email": "ravi@example.com"},
                {"name": "Partner team", "email": None},
                {"name": None, "email": "legacy@example.com"},
            ],
        )


class AssigneeEligibilityTests(unittest.TestCase):
    def setUp(self):
        _activate(MEETING_ROOT)
        from app.services.participant_identity import (
            INELIGIBLE_ASSIGNEE_MESSAGE,
            AssigneeEligibility,
        )
        from shared.database.models.organization_membership import OrganizationRole
        from shared.exceptions.common import ValidationError as AppValidationError

        self.Eligibility = AssigneeEligibility
        self.Role = OrganizationRole
        self.message = INELIGIBLE_ASSIGNEE_MESSAGE
        self.AppValidationError = AppValidationError
        self.meeting = SimpleNamespace(organization_id=uuid.uuid4())

    def test_every_current_membership_role_is_eligible(self):
        for role in self.Role:
            with self.subTest(role=role):
                lookup = MagicMock()
                lookup.get_role = AsyncMock(return_value=role)
                assignee = uuid.uuid4()
                _run(self.Eligibility(lookup).require_eligible(self.meeting, assignee))
                lookup.get_role.assert_awaited_once_with(
                    self.meeting.organization_id, assignee
                )

    def test_non_member_unknown_and_cross_organization_users_share_one_error(self):
        # get_role is scoped to the meeting's organization, so a user who only
        # belongs to another organization, or does not exist, returns None.
        lookup = MagicMock()
        lookup.get_role = AsyncMock(return_value=None)
        with self.assertRaises(self.AppValidationError) as raised:
            _run(self.Eligibility(lookup).require_eligible(self.meeting, uuid.uuid4()))
        self.assertEqual(raised.exception.message, self.message)


class _ServiceFixture(unittest.TestCase):
    def setUp(self):
        _activate(MEETING_ROOT)
        from app.repositories.followup_repository import FollowupRepository
        from app.repositories.task_repository import TaskRepository
        from app.services.followup_service import FollowUpService
        from app.services.meeting_service import MeetingService
        from app.services.participant_identity import (
            INELIGIBLE_ASSIGNEE_MESSAGE,
            AssigneeEligibility,
        )
        from app.services.task_service import TaskService
        from shared.database.models.followup import Followup, FollowupStatus
        from shared.database.models.meeting import Meeting
        from shared.database.models.organization_membership import OrganizationRole
        from shared.database.models.task import Task, TaskStatus
        from shared.exceptions.common import ForbiddenError, NotFoundError
        from shared.exceptions.common import ValidationError as AppValidationError
        from shared.schemas.followup import FollowupBase, FollowupUpdate
        from shared.schemas.task import TaskBase, TaskUpdate

        self.TaskService = TaskService
        self.FollowUpService = FollowUpService
        self.AssigneeEligibility = AssigneeEligibility
        self.ineligible = INELIGIBLE_ASSIGNEE_MESSAGE
        self.Task = Task
        self.TaskStatus = TaskStatus
        self.Followup = Followup
        self.FollowupStatus = FollowupStatus
        self.Role = OrganizationRole
        self.ForbiddenError = ForbiddenError
        self.NotFoundError = NotFoundError
        self.AppValidationError = AppValidationError
        self.FollowupBase = FollowupBase
        self.FollowupUpdate = FollowupUpdate
        self.TaskBase = TaskBase
        self.TaskUpdate = TaskUpdate

        self.now = datetime.now(timezone.utc)
        self.owner_id = uuid.uuid4()
        self.meeting = Meeting(
            id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            created_by=self.owner_id,
            title="Planning",
            participants=["Ravi", "Asha"],
        )
        self.session = MagicMock(spec=AsyncSession)
        self.session.commit = AsyncMock()
        self.meeting_service = MagicMock(spec=MeetingService)
        self.meeting_service.require_owned_meeting = AsyncMock(return_value=self.meeting)
        self.task_repository = MagicMock(spec=TaskRepository)
        self.task_repository.create = AsyncMock(side_effect=self._stamp)
        self.task_repository.update = AsyncMock(side_effect=lambda row: row)
        self.followup_repository = MagicMock(spec=FollowupRepository)
        self.followup_repository.create = AsyncMock(side_effect=self._stamp)
        self.followup_repository.update = AsyncMock(side_effect=lambda row: row)
        self.members: dict[uuid.UUID, object] = {}
        self.membership = MagicMock()
        self.membership.get_role = AsyncMock(side_effect=self._role)

    def _role(self, organization_id, user_id):
        if organization_id != self.meeting.organization_id:
            return None
        return self.members.get(user_id)

    def _stamp(self, row):
        row.id = row.id or uuid.uuid4()
        if hasattr(row, "updated_at"):
            row.created_at = row.updated_at = self.now
        else:
            row.created_at = self.now
        return row

    def _task_service(self, *, with_eligibility: bool = True):
        return self.TaskService(
            self.session,
            self.task_repository,
            self.meeting_service,
            self.AssigneeEligibility(self.membership) if with_eligibility else None,
        )

    def _task(self, **overrides):
        values = dict(
            id=uuid.uuid4(),
            meeting_id=self.meeting.id,
            title="Send plan",
            description=None,
            assignee_id=None,
            suggested_assignee_name="Ravi",
            due_at=None,
            status=self.TaskStatus.OPEN,
            version=1,
            created_at=self.now,
            updated_at=self.now,
        )
        values.update(overrides)
        return self.Task(**values)

    def _followup(self, **overrides):
        values = dict(
            id=uuid.uuid4(),
            meeting_id=self.meeting.id,
            subject="Plan",
            body_html="<p>Plan</p>",
            recipients=[],
            suggested_recipients=[{"name": "Ravi", "email": "ravi@example.com"}],
            recipients_confirmed_at=None,
            status=self.FollowupStatus.DRAFT,
            scheduled_at=None,
            sent_at=None,
            created_at=self.now,
        )
        values.update(overrides)
        return self.Followup(**values)


class TaskAssigneePolicyTests(_ServiceFixture):
    def test_owner_assigns_unique_eligible_member(self):
        member = uuid.uuid4()
        self.members[member] = self.Role.MEMBER
        result = _run(
            self._task_service().create_task(
                self.TaskBase(meeting_id=str(self.meeting.id), title="T", assignee_id=str(member)),
                self.owner_id,
            )
        )
        self.assertEqual(result.assignee_id, str(member))
        self.assertIsNone(result.suggested_assignee_name)
        self.session.commit.assert_awaited_once()

    def test_unknown_and_non_member_users_are_rejected_identically_without_commit(self):
        outsider = uuid.uuid4()  # member of a different organization only
        messages = []
        for candidate in (uuid.uuid4(), outsider):
            with self.subTest(candidate=candidate):
                with self.assertRaises(self.AppValidationError) as raised:
                    _run(
                        self._task_service().create_task(
                            self.TaskBase(
                                meeting_id=str(self.meeting.id),
                                title="T",
                                assignee_id=str(candidate),
                            ),
                            self.owner_id,
                        )
                    )
                messages.append(raised.exception.message)
        self.assertEqual(messages, [self.ineligible, self.ineligible])
        self.task_repository.create.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    def test_cross_owner_caller_is_rejected_before_any_identity_lookup(self):
        self.meeting_service.require_owned_meeting = AsyncMock(
            side_effect=self.NotFoundError("Meeting not found.")
        )
        member = uuid.uuid4()
        self.members[member] = self.Role.MEMBER
        with self.assertRaises(self.NotFoundError):
            _run(
                self._task_service().create_task(
                    self.TaskBase(
                        meeting_id=str(self.meeting.id), title="T", assignee_id=str(member)
                    ),
                    uuid.uuid4(),
                )
            )
        self.task_repository.get_by_id = AsyncMock(return_value=self._task())
        with self.assertRaises(self.NotFoundError):
            _run(
                self._task_service().update_task(
                    str(uuid.uuid4()), self.TaskUpdate(assignee_id=str(member), expected_version=1), uuid.uuid4()
                )
            )
        self.membership.get_role.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    def test_assignment_fails_closed_without_eligibility_checker(self):
        member = uuid.uuid4()
        self.members[member] = self.Role.OWNER
        with self.assertRaises(self.AppValidationError):
            _run(
                self._task_service(with_eligibility=False).create_task(
                    self.TaskBase(
                        meeting_id=str(self.meeting.id), title="T", assignee_id=str(member)
                    ),
                    self.owner_id,
                )
            )
        self.session.commit.assert_not_awaited()

    def test_transcript_name_is_not_accepted_as_assignee(self):
        task = self._task()
        self.task_repository.get_by_id = AsyncMock(return_value=task)
        with self.assertRaises(self.AppValidationError):
            _run(
                self._task_service().update_task(
                    str(task.id), self.TaskUpdate(assignee_id="Ravi", expected_version=1), self.owner_id
                )
            )
        self.assertIsNone(task.assignee_id)
        self.membership.get_role.assert_not_awaited()

    def test_update_assigns_admin_keeps_suggestion_and_clearing_needs_no_lookup(self):
        admin = uuid.uuid4()
        self.members[admin] = self.Role.ADMIN
        task = self._task()
        self.task_repository.get_by_id = AsyncMock(return_value=task)
        assigned = _run(
            self._task_service().update_task(
                str(task.id), self.TaskUpdate(assignee_id=str(admin), expected_version=1), self.owner_id
            )
        )
        self.assertEqual(assigned.assignee_id, str(admin))
        self.assertEqual(assigned.suggested_assignee_name, "Ravi")

        self.membership.get_role.reset_mock()
        cleared = _run(
            self._task_service().update_task(
                str(task.id), self.TaskUpdate(assignee_id=None, expected_version=2), self.owner_id
            )
        )
        self.assertIsNone(cleared.assignee_id)
        self.membership.get_role.assert_not_awaited()

    def test_partial_failure_leaves_task_unchanged(self):
        task = self._task(title="Original")
        self.task_repository.get_by_id = AsyncMock(return_value=task)
        with self.assertRaises(self.AppValidationError):
            _run(
                self._task_service().update_task(
                    str(task.id),
                    self.TaskUpdate(title="Changed", assignee_id=str(uuid.uuid4()), expected_version=1),
                    self.owner_id,
                )
            )
        self.assertEqual(task.title, "Original")
        self.task_repository.update.assert_not_awaited()


class FollowupRecipientPolicyTests(_ServiceFixture):
    def _service(self):
        return self.FollowUpService(self.session, self.followup_repository, self.meeting_service)

    def test_owner_created_recipients_are_confirmed_and_empty_list_is_not(self):
        confirmed = _run(
            self._service().create_followup(
                self.FollowupBase(
                    meeting_id=str(self.meeting.id),
                    subject="S",
                    body_html="<p>B</p>",
                    recipients=["asha@example.com"],
                ),
                self.owner_id,
            )
        )
        self.assertEqual(confirmed.recipients, ["asha@example.com"])
        self.assertIsNotNone(confirmed.recipients_confirmed_at)
        self.assertEqual(confirmed.suggested_recipients, [])

        unconfirmed = _run(
            self._service().create_followup(
                self.FollowupBase(
                    meeting_id=str(self.meeting.id), subject="S", body_html="<p>B</p>", recipients=[]
                ),
                self.owner_id,
            )
        )
        self.assertIsNone(unconfirmed.recipients_confirmed_at)

    def test_ai_draft_exposes_suggestions_until_owner_confirms(self):
        draft = self._followup()
        self.followup_repository.get_by_id = AsyncMock(return_value=draft)
        before = _run(self._service().get_followup(str(draft.id), self.owner_id))
        self.assertEqual(before.recipients, [])
        self.assertIsNone(before.recipients_confirmed_at)
        self.assertEqual(str(before.suggested_recipients[0].email), "ravi@example.com")

        after = _run(
            self._service().update_followup(
                str(draft.id),
                self.FollowupUpdate(recipients=["ravi@example.com"]),
                self.owner_id,
            )
        )
        self.assertEqual(after.recipients, ["ravi@example.com"])
        self.assertIsNotNone(after.recipients_confirmed_at)
        # Suggestions are kept as provenance; they are not rewritten.
        self.assertEqual(len(after.suggested_recipients), 1)

    def test_content_edit_keeps_confirmation_and_clearing_revokes_it(self):
        confirmed_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        draft = self._followup(recipients=["asha@example.com"], recipients_confirmed_at=confirmed_at)
        self.followup_repository.get_by_id = AsyncMock(return_value=draft)
        edited = _run(
            self._service().update_followup(
                str(draft.id), self.FollowupUpdate(subject="New"), self.owner_id
            )
        )
        self.assertEqual(edited.recipients_confirmed_at, confirmed_at)
        cleared = _run(
            self._service().update_followup(
                str(draft.id), self.FollowupUpdate(recipients=[]), self.owner_id
            )
        )
        self.assertIsNone(cleared.recipients_confirmed_at)

    def test_delivery_states_are_rejected_while_sending_is_unavailable(self):
        for status in ("scheduled", "sent", "failed"):
            with self.subTest(status=status):
                draft = self._followup()
                self.followup_repository.get_by_id = AsyncMock(return_value=draft)
                with self.assertRaises(self.AppValidationError):
                    _run(
                        self._service().update_followup(
                            str(draft.id), self.FollowupUpdate(status=status), self.owner_id
                        )
                    )
                self.assertEqual(draft.status, self.FollowupStatus.DRAFT)
        self.followup_repository.update.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    def test_cross_owner_cannot_confirm_recipients(self):
        draft = self._followup()
        self.followup_repository.get_by_id = AsyncMock(return_value=draft)
        self.meeting_service.require_owned_meeting = AsyncMock(
            side_effect=self.NotFoundError("Meeting not found.")
        )
        with self.assertRaises(self.NotFoundError):
            _run(
                self._service().update_followup(
                    str(draft.id),
                    self.FollowupUpdate(recipients=["attacker@example.com"]),
                    uuid.uuid4(),
                )
            )
        self.assertEqual(draft.recipients, [])
        self.assertIsNone(draft.recipients_confirmed_at)


class MeetingRouteWiringTests(unittest.TestCase):
    def test_task_route_dependency_installs_membership_eligibility(self):
        _activate(MEETING_ROOT)
        routes = importlib.import_module("app.routes.tasks")
        from app.services.participant_identity import AssigneeEligibility

        session = MagicMock(spec=AsyncSession)
        service = _run(routes.get_task_service(session, MagicMock()))
        self.assertIsInstance(service._assignee_eligibility, AssigneeEligibility)


class GatewayClientPolicyTests(unittest.TestCase):
    def test_gateway_create_requests_never_forward_ai_only_fields(self):
        _activate(GATEWAY_ROOT)
        client_module = importlib.import_module("app.services.meeting_client")
        from shared.schemas.followup import FollowupBase
        from shared.schemas.task import TaskBase

        client = object.__new__(client_module.MeetingServiceClient)
        now = datetime.now(timezone.utc).isoformat()
        client._request = AsyncMock(
            side_effect=[
                {
                    "id": str(uuid.uuid4()),
                    "meeting_id": str(MEETING_ID),
                    "title": "T",
                    "status": "open",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "id": str(uuid.uuid4()),
                    "meeting_id": str(MEETING_ID),
                    "subject": "S",
                    "body_html": "<p>B</p>",
                    "recipients": [],
                    "created_at": now,
                },
            ]
        )
        identity = {"user_id": uuid.uuid4(), "request_id": None}
        _run(
            client.create_task(
                str(MEETING_ID),
                TaskBase(meeting_id=str(MEETING_ID), title="T", suggested_assignee_name="Ravi"),
                **identity,
            )
        )
        _run(
            client.create_followup(
                str(MEETING_ID),
                FollowupBase(
                    meeting_id=str(MEETING_ID),
                    subject="S",
                    body_html="<p>B</p>",
                    recipients=[],
                    suggested_recipients=[{"name": "Ravi"}],
                ),
                **identity,
            )
        )
        task_payload = client._request.await_args_list[0].args[2]
        followup_payload = client._request.await_args_list[1].args[2]
        self.assertNotIn("suggested_assignee_name", task_payload)
        self.assertNotIn("meeting_id", task_payload)
        self.assertNotIn("suggested_recipients", followup_payload)


class MigrationPolicyTests(unittest.TestCase):
    def _module(self):
        path = BACKEND_ROOT / "migrations" / "versions" / "0017_participant_identity_policy.py"
        spec = importlib.util.spec_from_file_location("migration_0017", path)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        return module

    def test_migration_is_additive_and_follows_reconciliation_indexes(self):
        module = self._module()
        self.assertEqual(module.revision, "0017_participant_identity_policy")
        self.assertEqual(module.down_revision, "0016_transcript_work_indexes")
        output = io.StringIO()
        context = MigrationContext.configure(
            dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
        )
        with Operations.context(context):
            module.upgrade()
        upgrade_ddl = output.getvalue()
        self.assertIn("ALTER TABLE tasks ADD COLUMN suggested_assignee_name TEXT", upgrade_ddl)
        self.assertIn("ck_tasks_suggested_assignee_name_length", upgrade_ddl)
        self.assertIn(
            "ALTER TABLE followups ADD COLUMN suggested_recipients JSONB "
            "DEFAULT '[]'::jsonb NOT NULL",
            upgrade_ddl,
        )
        self.assertIn(
            "ALTER TABLE followups ADD COLUMN recipients_confirmed_at TIMESTAMP WITH TIME ZONE",
            upgrade_ddl,
        )
        # Existing rows are not rewritten: no UPDATE/DELETE of prior data.
        self.assertNotIn("UPDATE ", upgrade_ddl.upper())
        self.assertNotIn("DELETE ", upgrade_ddl.upper())

        output = io.StringIO()
        context = MigrationContext.configure(
            dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
        )
        with Operations.context(context):
            module.downgrade()
        downgrade_ddl = output.getvalue()
        for column in ("recipients_confirmed_at", "suggested_recipients", "suggested_assignee_name"):
            self.assertIn(f"DROP COLUMN {column}", downgrade_ddl)

    def test_orm_models_match_migration(self):
        from shared.database.models.followup import Followup
        from shared.database.models.task import Task

        self.assertTrue(Task.__table__.c.suggested_assignee_name.nullable)
        self.assertIn(
            "ck_tasks_suggested_assignee_name_length",
            {constraint.name for constraint in Task.__table__.constraints},
        )
        self.assertFalse(Followup.__table__.c.suggested_recipients.nullable)
        self.assertIsNotNone(Followup.__table__.c.suggested_recipients.server_default)
        self.assertTrue(Followup.__table__.c.recipients_confirmed_at.nullable)


if __name__ == "__main__":
    unittest.main()
