"""Opt-in PostgreSQL checks for the participant identity policy (Phase 3).

Runs the real Meeting Service task/follow-up services and organization
membership repository against an explicitly approved, migrated, disposable
PostgreSQL target. Skipped unless RUN_POSTGRES_INTEGRATION=1.
"""

from __future__ import annotations

import os
import sys
import unittest
import uuid
from pathlib import Path

from sqlalchemy import delete, select

from backend.tests.integration_target_safety import validate_postgres_target

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@unittest.skipUnless(
    os.environ.get("RUN_POSTGRES_INTEGRATION") == "1",
    "Set RUN_POSTGRES_INTEGRATION=1 to run PostgreSQL integration tests",
)
class ParticipantIdentityPostgresIntegrationTestCase(unittest.IsolatedAsyncioTestCase):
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
        test_database_url, _ = validate_postgres_target(
            test_url=os.environ.get("POSTGRES_INTEGRATION_TEST_DATABASE_URL"),
            application_url=os.environ.get("DATABASE_URL"),
            expected_host=os.environ.get("POSTGRES_TEST_EXPECTED_HOST"),
            expected_port=os.environ.get("POSTGRES_TEST_EXPECTED_PORT"),
            expected_database=os.environ.get("POSTGRES_TEST_EXPECTED_DATABASE"),
        )
        await init_database(
            test_database_url,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout,
            pool_recycle=settings.database_pool_recycle,
            echo=False,
        )
        self.session_factory = get_session_factory()
        self.owner_id, self.member_id, self.outsider_id = (uuid.uuid4() for _ in range(3))
        self.org_id, self.other_org_id = uuid.uuid4(), uuid.uuid4()
        self.meeting_id = uuid.uuid4()

    async def asyncTearDown(self) -> None:
        from shared.database.models.meeting import Meeting
        from shared.database.models.organization import Organization
        from shared.database.models.user import User
        from shared.database.session import close_database

        try:
            async with self.session_factory() as session:
                await session.execute(delete(Meeting).where(Meeting.id == self.meeting_id))
                await session.execute(
                    delete(Organization).where(
                        Organization.id.in_([self.org_id, self.other_org_id])
                    )
                )
                await session.execute(
                    delete(User).where(
                        User.id.in_([self.owner_id, self.member_id, self.outsider_id])
                    )
                )
                await session.commit()
        finally:
            await close_database()

    async def _seed(self) -> None:
        from shared.database.models.followup import Followup
        from shared.database.models.meeting import Meeting
        from shared.database.models.organization import Organization
        from shared.database.models.organization_membership import (
            OrganizationMembership,
            OrganizationRole,
        )
        from shared.database.models.task import Task
        from shared.database.models.user import User

        async with self.session_factory() as session:
            session.add_all(
                [
                    User(id=user_id, email=f"p3-{user_id}@example.test", password_hash="integration-hash")
                    for user_id in (self.owner_id, self.member_id, self.outsider_id)
                ]
            )
            session.add_all(
                [
                    Organization(id=self.org_id, name="Phase 3 org"),
                    Organization(id=self.other_org_id, name="Other org"),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    OrganizationMembership(
                        organization_id=self.org_id, user_id=self.owner_id, role=OrganizationRole.OWNER
                    ),
                    OrganizationMembership(
                        organization_id=self.org_id, user_id=self.member_id, role=OrganizationRole.MEMBER
                    ),
                    OrganizationMembership(
                        organization_id=self.other_org_id,
                        user_id=self.outsider_id,
                        role=OrganizationRole.MEMBER,
                    ),
                    Meeting(
                        id=self.meeting_id,
                        organization_id=self.org_id,
                        created_by=self.owner_id,
                        title="Phase 3 integration",
                        participants=["Ravi"],
                    ),
                ]
            )
            await session.flush()
            self.task_id, self.followup_id = uuid.uuid4(), uuid.uuid4()
            task = Task(id=self.task_id, meeting_id=self.meeting_id, title="Send plan", suggested_assignee_name="Ravi")
            followup = Followup(
                id=self.followup_id,
                meeting_id=self.meeting_id,
                subject="Plan",
                body_html="<p>Plan</p>",
                recipients=[],
                suggested_recipients=[{"name": "Ravi", "email": "ravi@example.com"}],
            )
            session.add_all([task, followup])
            await session.commit()

    def _services(self, session):
        from app.repositories.followup_repository import FollowupRepository
        from app.repositories.meeting_repository import MeetingRepository
        from app.repositories.organization_repository import OrganizationRepository
        from app.repositories.task_repository import TaskRepository
        from app.repositories.transcript_repository import TranscriptRepository
        from app.services.followup_service import FollowUpService
        from app.services.meeting_service import MeetingService
        from app.services.participant_identity import AssigneeEligibility
        from app.services.task_service import TaskService

        meeting_service = MeetingService(
            session, MeetingRepository(session), TranscriptRepository(session)
        )
        return (
            TaskService(
                session,
                TaskRepository(session),
                meeting_service,
                AssigneeEligibility(OrganizationRepository(session)),
            ),
            FollowUpService(session, FollowupRepository(session), meeting_service),
        )

    async def test_membership_scoped_assignment_and_owner_confirmed_recipients(self) -> None:
        from shared.database.models.followup import Followup
        from shared.database.models.task import Task
        from shared.exceptions.common import ValidationError as AppValidationError
        from shared.schemas.followup import FollowupUpdate
        from shared.schemas.task import TaskUpdate

        await self._seed()

        async with self.session_factory() as session:
            tasks, followups = self._services(session)
            # Supply the current optimistic-concurrency token so these checks
            # reach membership validation rather than failing schema validation.
            version = (await tasks.get_task(str(self.task_id), self.owner_id)).version
            for candidate in (self.outsider_id, uuid.uuid4()):
                with self.assertRaises(AppValidationError):
                    await tasks.update_task(
                        str(self.task_id), TaskUpdate(assignee_id=str(candidate), expected_version=version), self.owner_id
                    )
                await session.rollback()

            assigned = await tasks.update_task(
                str(self.task_id), TaskUpdate(assignee_id=str(self.member_id), expected_version=version), self.owner_id
            )
            self.assertEqual(assigned.assignee_id, str(self.member_id))
            self.assertEqual(assigned.version, version + 1)
            self.assertEqual(assigned.suggested_assignee_name, "Ravi")

            draft = await followups.get_followup(str(self.followup_id), self.owner_id)
            self.assertEqual(draft.recipients, [])
            self.assertIsNone(draft.recipients_confirmed_at)
            confirmed = await followups.update_followup(
                str(self.followup_id),
                FollowupUpdate(recipients=["ravi@example.com"]),
                self.owner_id,
            )
            self.assertIsNotNone(confirmed.recipients_confirmed_at)
            with self.assertRaises(AppValidationError):
                await followups.update_followup(
                    str(self.followup_id), FollowupUpdate(status="sent"), self.owner_id
                )
            await session.rollback()

        async with self.session_factory() as session:
            task_row = (await session.execute(select(Task).where(Task.id == self.task_id))).scalar_one()
            followup_row = (
                await session.execute(select(Followup).where(Followup.id == self.followup_id))
            ).scalar_one()
            self.assertEqual(task_row.assignee_id, self.member_id)
            self.assertEqual(followup_row.recipients, ["ravi@example.com"])
            self.assertEqual(followup_row.status.value, "draft")
            self.assertEqual(
                followup_row.suggested_recipients,
                [{"name": "Ravi", "email": "ravi@example.com"}],
            )


if __name__ == "__main__":
    unittest.main()
