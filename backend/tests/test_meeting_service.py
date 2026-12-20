"""Unit tests for meeting-service use cases."""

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
from sqlalchemy.ext.asyncio import AsyncSession

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _load_service():
    for key in list(sys.modules):
        if key == "app" or key.startswith("app."):
            del sys.modules[key]
    while str(MEETING_ROOT) in sys.path:
        sys.path.remove(str(MEETING_ROOT))
    sys.path.insert(0, str(MEETING_ROOT))
    return importlib.import_module("app.services.meeting_service").MeetingService


class MeetingServiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.MeetingService = _load_service()

        from app.repositories.meeting_repository import MeetingRepository
        from app.repositories.organization_repository import OrganizationRepository
        from app.repositories.transcript_repository import TranscriptRepository
        from shared.database.models.organization_membership import OrganizationRole
        from shared.database.models.meeting import Meeting, MeetingStatus as ORMMeetingStatus
        from shared.database.models.transcript import Transcript
        from shared.exceptions.common import ConflictError, ForbiddenError, NotFoundError
        from shared.exceptions.common import ValidationError as AppValidationError
        from shared.schemas.meeting import MeetingCreateRequest, MeetingStatus, MeetingUpdate
        from shared.schemas.transcript import TranscriptBase, TranscriptSegment

        self.Meeting = Meeting
        self.ORMMeetingStatus = ORMMeetingStatus
        self.Transcript = Transcript
        self.ConflictError = ConflictError
        self.ForbiddenError = ForbiddenError
        self.NotFoundError = NotFoundError
        self.AppValidationError = AppValidationError
        self.MeetingCreateRequest = MeetingCreateRequest
        self.MeetingStatus = MeetingStatus
        self.MeetingUpdate = MeetingUpdate
        self.TranscriptBase = TranscriptBase
        self.TranscriptSegment = TranscriptSegment

        self.session = MagicMock(spec=AsyncSession)
        self.session.commit = AsyncMock()
        self.meeting_repository = MagicMock(spec=MeetingRepository)
        self.organization_repository = MagicMock(spec=OrganizationRepository)
        self.organization_repository.get_role = AsyncMock(return_value=OrganizationRole.OWNER)
        self.transcript_repository = MagicMock(spec=TranscriptRepository)
        self.transcript_index_job_repository = MagicMock()
        self.transcript_index_job_repository.register_for_revision = AsyncMock()
        self.transcript_index_job_repository.fence_meeting_jobs = AsyncMock(return_value=1)
        self.transcript_index_cleanup_job_repository = MagicMock()
        self.transcript_index_cleanup_job_repository.register_meeting_deleted = AsyncMock()
        self.meeting_repository.create = AsyncMock()
        self.meeting_repository.get_by_id = AsyncMock()
        self.meeting_repository.list_by_organization = AsyncMock()
        self.meeting_repository.count_by_organization = AsyncMock()
        self.meeting_repository.list_by_owner = AsyncMock()
        self.meeting_repository.count_by_owner = AsyncMock()
        self.meeting_repository.update = AsyncMock()
        self.meeting_repository.update_status = AsyncMock()
        self.transcript_repository.create = AsyncMock()
        self.transcript_repository.get_by_meeting_id = AsyncMock()
        self.transcript_repository.create_revision = AsyncMock()
        self.transcript_repository.get_revision = AsyncMock()
        self.service = self.MeetingService(
            self.session,
            self.meeting_repository,
            self.transcript_repository,
            self.organization_repository,
            self.transcript_index_job_repository,
            self.transcript_index_cleanup_job_repository,
        )
        self.user_id = uuid.uuid4()

    def _meeting(self) -> object:
        now = datetime.now(timezone.utc)
        return self.Meeting(
            id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            created_by=self.user_id,
            title="Weekly sync",
            participants=["alice@example.com"],
            status=self.ORMMeetingStatus.PENDING,
            created_at=now,
            updated_at=now,
        )

    def _transcript(self, meeting_id: uuid.UUID | None = None) -> object:
        now = datetime.now(timezone.utc)
        return self.Transcript(
            id=uuid.uuid4(),
            meeting_id=meeting_id or uuid.uuid4(),
            revision_number=1,
            segments=[{"index": 0, "text": "Plan the release."}],
            language="en",
            created_at=now,
            updated_at=now,
        )

    def test_create_meeting_maps_payload_and_commits_once(self) -> None:
        organization_id = uuid.uuid4()
        created = self._meeting()
        created.timezone_name = "Asia/Kolkata"
        self.meeting_repository.create.return_value = created
        payload = self.MeetingCreateRequest(
            organization_id=str(organization_id),
            title="Planning",
            description="Q4 planning",
            timezone_name="Asia/Kolkata",
            participants=["alice@example.com"],
        )

        result = asyncio.run(self.service.create_meeting(payload, self.user_id))

        submitted = self.meeting_repository.create.await_args.args[0]
        self.assertEqual(submitted.organization_id, organization_id)
        self.assertEqual(submitted.created_by, self.user_id)
        self.assertEqual(submitted.status, self.ORMMeetingStatus.PENDING)
        self.assertEqual(submitted.timezone_name, "Asia/Kolkata")
        self.assertEqual(submitted.participants, ["alice@example.com"])
        self.assertEqual(result.id, str(created.id))
        self.assertEqual(result.timezone_name, "Asia/Kolkata")
        self.session.commit.assert_awaited_once()
        self.organization_repository.get_role.assert_awaited_once_with(
            organization_id, self.user_id
        )

    def test_nonmember_cannot_create_meeting(self) -> None:
        from shared.exceptions.common import ForbiddenError

        self.organization_repository.get_role.return_value = None
        organization_id = uuid.uuid4()
        payload = self.MeetingCreateRequest(
            organization_id=str(organization_id), title="Planning"
        )
        with self.assertRaises(ForbiddenError):
            asyncio.run(self.service.create_meeting(payload, self.user_id))
        self.meeting_repository.create.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    def test_personal_organization_response_is_owner_scoped(self) -> None:
        organization = type(
            "OrganizationStub",
            (),
            {
                "id": uuid.uuid4(),
                "name": "Personal workspace",
                "created_at": datetime.now(timezone.utc),
            },
        )()
        self.organization_repository.get_personal_for_user.return_value = organization
        result = asyncio.run(self.service.get_personal_organization(self.user_id))
        self.assertEqual(result.id, str(organization.id))
        self.assertEqual(result.role, "owner")
        self.organization_repository.get_personal_for_user.assert_awaited_once_with(
            self.user_id
        )

    def test_invalid_meeting_uuid_raises_validation_error_without_commit(self) -> None:
        payload = self.MeetingCreateRequest(
            organization_id="not-a-uuid",
            title="Planning",
        )

        with self.assertRaises(self.AppValidationError):
            asyncio.run(self.service.create_meeting(payload, self.user_id))

        self.meeting_repository.create.assert_not_called()
        self.session.commit.assert_not_called()

    def test_create_and_update_timezone_contracts_validate_iana_names(self) -> None:
        valid = self.MeetingCreateRequest(
            organization_id=str(uuid.uuid4()),
            title="Planning",
            timezone_name="America/New_York",
        )
        self.assertEqual(valid.timezone_name, "America/New_York")
        self.assertIsNone(self.MeetingCreateRequest(
            organization_id=str(uuid.uuid4()), title="Legacy meeting"
        ).timezone_name)
        self.assertEqual(
            self.MeetingUpdate(timezone_name="Asia/Kathmandu").timezone_name,
            "Asia/Kathmandu",
        )
        self.assertIsNone(self.MeetingUpdate(timezone_name=None).timezone_name)
        for invalid in ("Invalid/Timezone", "", " Asia/Kolkata "):
            with self.subTest(invalid=invalid):
                with self.assertRaises(PydanticValidationError):
                    self.MeetingCreateRequest(
                        organization_id=str(uuid.uuid4()),
                        title="Planning",
                        timezone_name=invalid,
                    )
                with self.assertRaises(PydanticValidationError):
                    self.MeetingUpdate(timezone_name=invalid)

    def test_get_meeting_returns_public_dto_without_commit(self) -> None:
        meeting = self._meeting()
        self.meeting_repository.get_by_id.return_value = meeting

        result = asyncio.run(self.service.get_meeting(str(meeting.id), self.user_id))

        self.assertEqual(result.id, str(meeting.id))
        self.assertEqual(result.status, self.MeetingStatus.PENDING)
        self.meeting_repository.get_by_id.assert_awaited_once_with(meeting.id)
        self.session.commit.assert_not_called()

    def test_get_missing_meeting_raises_not_found_without_commit(self) -> None:
        self.meeting_repository.get_by_id.return_value = None

        with self.assertRaises(self.NotFoundError):
            asyncio.run(self.service.get_meeting(str(uuid.uuid4()), self.user_id))

        self.session.commit.assert_not_called()

    def test_list_meetings_builds_paginated_response_without_commit(self) -> None:
        organization_id = uuid.uuid4()
        meeting = self._meeting()
        self.meeting_repository.list_by_organization.return_value = [meeting]
        self.meeting_repository.count_by_organization.return_value = 41

        result = asyncio.run(
            self.service.list_meetings(
                str(organization_id),
                page=3,
                limit=20,
                offset=40,
            )
        )

        self.assertEqual([item.id for item in result.items], [str(meeting.id)])
        self.assertEqual(result.pagination.page, 3)
        self.assertEqual(result.pagination.page_size, 20)
        self.assertEqual(result.pagination.total, 41)
        self.assertEqual(result.pagination.total_pages, 3)
        self.meeting_repository.list_by_organization.assert_awaited_once_with(
            organization_id,
            limit=20,
            offset=40,
        )
        self.meeting_repository.count_by_organization.assert_awaited_once_with(
            organization_id
        )
        self.session.commit.assert_not_called()

    def test_owned_meeting_list_maps_latest_job_status_and_pagination(self) -> None:
        from shared.jobs.lifecycle import JobStatus

        meeting = self._meeting()
        meeting.status = self.ORMMeetingStatus.PROCESSING
        self.meeting_repository.list_by_owner.return_value = [(meeting, JobStatus.RUNNING.value)]
        self.meeting_repository.count_by_owner.return_value = 21
        result = asyncio.run(self.service.list_owned_meetings(
            self.user_id, page=2, limit=20, offset=20
        ))
        self.assertEqual(result.items[0].id, str(meeting.id))
        self.assertEqual(result.items[0].status, self.MeetingStatus.PROCESSING)
        self.assertEqual(result.items[0].processing_status, JobStatus.RUNNING)
        self.assertEqual(result.pagination.total, 21)
        self.meeting_repository.list_by_owner.assert_awaited_once_with(
            self.user_id, limit=20, offset=20
        )
        self.meeting_repository.count_by_owner.assert_awaited_once_with(self.user_id)
        self.session.commit.assert_not_called()

    def test_update_status_maps_enum_and_commits_once(self) -> None:
        meeting = self._meeting()
        meeting.status = self.ORMMeetingStatus.READY
        self.meeting_repository.get_by_id.return_value = meeting
        self.meeting_repository.latest_processing_job.return_value = None
        self.meeting_repository.update_status.return_value = meeting

        result = asyncio.run(
            self.service.update_meeting_status(
                str(meeting.id),
                self.MeetingStatus.READY,
                self.user_id,
            )
        )

        self.meeting_repository.update_status.assert_awaited_once_with(
            meeting,
            self.ORMMeetingStatus.READY,
        )
        self.meeting_repository.get_by_id.assert_awaited_once_with(
            meeting.id, for_update=True
        )
        self.meeting_repository.latest_processing_job.assert_awaited_once_with(
            meeting.id, self.user_id
        )
        self.assertEqual(result.status, self.MeetingStatus.READY)
        self.session.commit.assert_awaited_once()

    def test_update_status_rejects_manual_override_after_job_registration(self) -> None:
        meeting = self._meeting()
        self.meeting_repository.get_by_id.return_value = meeting
        self.meeting_repository.latest_processing_job.return_value = object()

        with self.assertRaisesRegex(
            self.ConflictError, "controlled by its processing job"
        ):
            asyncio.run(
                self.service.update_meeting_status(
                    str(meeting.id), self.MeetingStatus.FAILED, self.user_id
                )
            )

        self.meeting_repository.update_status.assert_not_called()
        self.session.commit.assert_not_called()

    def test_update_status_missing_meeting_does_not_commit(self) -> None:
        self.meeting_repository.get_by_id.return_value = None

        with self.assertRaises(self.NotFoundError):
            asyncio.run(
                self.service.update_meeting_status(
                    str(uuid.uuid4()),
                    self.MeetingStatus.READY,
                    self.user_id,
                )
            )

        self.meeting_repository.update_status.assert_not_called()
        self.session.commit.assert_not_called()

    def test_update_meeting_cannot_replace_participants_outside_the_participant_api(self) -> None:
        meeting = self._meeting()
        meeting.participants = ["alice@example.com"]
        self.meeting_repository.get_by_id.return_value = meeting
        payload = self.MeetingUpdate(title="Renamed", participants=["bob@example.com"])

        with self.assertRaises(self.AppValidationError):
            asyncio.run(self.service.update_meeting(str(meeting.id), payload, self.user_id))

        self.assertEqual(meeting.participants, ["alice@example.com"])
        self.assertNotEqual(meeting.title, "Renamed")
        self.meeting_repository.update.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    def test_update_meeting_applies_only_supplied_fields_and_commits_once(self) -> None:
        meeting = self._meeting()
        meeting.description = "Existing description"
        meeting.scheduled_at = datetime(2026, 9, 7, tzinfo=timezone.utc)
        meeting.participants = ["alice@example.com"]
        self.meeting_repository.get_by_id.return_value = meeting
        self.meeting_repository.update.return_value = meeting
        payload = self.MeetingUpdate(
            title="Updated weekly sync",
            # An unchanged list is accepted as a no-op; participants are changed
            # through the dedicated participant endpoints (see the next test).
            participants=["Alice@Example.com"],
            timezone_name="America/New_York",
        )

        result = asyncio.run(self.service.update_meeting(str(meeting.id), payload, self.user_id))

        self.assertEqual(meeting.title, "Updated weekly sync")
        self.assertEqual(meeting.participants, ["alice@example.com"])
        self.assertEqual(meeting.timezone_name, "America/New_York")
        self.assertEqual(meeting.description, "Existing description")
        self.assertEqual(
            meeting.scheduled_at,
            datetime(2026, 9, 7, tzinfo=timezone.utc),
        )
        self.meeting_repository.get_by_id.assert_awaited_once_with(meeting.id)
        self.meeting_repository.update.assert_awaited_once_with(meeting)
        self.session.commit.assert_awaited_once()
        self.session.rollback.assert_not_called()
        self.assertEqual(result.id, str(meeting.id))
        self.assertEqual(result.title, "Updated weekly sync")
        self.assertEqual(result.description, "Existing description")
        self.assertEqual(result.timezone_name, "America/New_York")

    def test_meeting_update_schema_accepts_non_nullable_mutable_values(self) -> None:
        payload = self.MeetingUpdate(
            title="Updated weekly sync",
            participants=["alice@example.com"],
        )

        self.assertEqual(payload.title, "Updated weekly sync")
        self.assertEqual(payload.participants, ["alice@example.com"])

    def test_meeting_update_schema_allows_clearing_nullable_fields(self) -> None:
        payload = self.MeetingUpdate(description=None, scheduled_at=None)

        self.assertEqual(
            payload.model_dump(exclude_unset=True),
            {"description": None, "scheduled_at": None},
        )

    def test_meeting_update_schema_rejects_null_non_nullable_fields(self) -> None:
        with self.assertRaises(PydanticValidationError):
            self.MeetingUpdate(title=None)

        with self.assertRaises(PydanticValidationError):
            self.MeetingUpdate(participants=None)

    def test_update_meeting_missing_entity_does_not_commit(self) -> None:
        self.meeting_repository.get_by_id.return_value = None

        with self.assertRaisesRegex(self.NotFoundError, "Meeting not found."):
            asyncio.run(
                self.service.update_meeting(
                    str(uuid.uuid4()),
                    self.MeetingUpdate(title="Updated weekly sync"),
                    self.user_id,
                )
            )

        self.meeting_repository.update.assert_not_called()
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_update_meeting_invalid_uuid_does_not_query_or_commit(self) -> None:
        with self.assertRaises(self.AppValidationError):
            asyncio.run(
                self.service.update_meeting(
                    "not-a-uuid",
                    self.MeetingUpdate(title="Updated weekly sync"),
                    self.user_id,
                )
            )

        self.meeting_repository.get_by_id.assert_not_called()
        self.meeting_repository.update.assert_not_called()
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_update_meeting_persistence_error_propagates_without_commit(self) -> None:
        meeting = self._meeting()
        self.meeting_repository.get_by_id.return_value = meeting
        self.meeting_repository.update.side_effect = RuntimeError("database failed")

        with self.assertRaisesRegex(RuntimeError, "database failed"):
            asyncio.run(
                self.service.update_meeting(
                    str(meeting.id),
                    self.MeetingUpdate(title="Updated weekly sync"),
                    self.user_id,
                )
            )

        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_create_transcript_converts_segments_and_commits_once(self) -> None:
        meeting = self._meeting()
        created = self._transcript(meeting.id)
        self.meeting_repository.get_by_id.return_value = meeting
        self.transcript_repository.get_by_meeting_id.return_value = None
        self.transcript_repository.create.return_value = created
        payload = self.TranscriptBase(
            meeting_id=str(meeting.id),
            segments=[self.TranscriptSegment(index=0, text="Plan the release.")],
            language="en",
        )

        result = asyncio.run(self.service.create_transcript(payload, self.user_id))

        submitted = self.transcript_repository.create.await_args.args[0]
        self.assertEqual(submitted.meeting_id, meeting.id)
        self.assertEqual(submitted.segments, [{"index": 0, "speaker": None, "text": "Plan the release.", "start_ms": None, "end_ms": None}])
        self.assertEqual(result.id, str(created.id))
        self.session.commit.assert_awaited_once()

    def test_create_transcript_missing_meeting_does_not_commit(self) -> None:
        self.meeting_repository.get_by_id.return_value = None
        payload = self.TranscriptBase(meeting_id=str(uuid.uuid4()))

        with self.assertRaises(self.NotFoundError):
            asyncio.run(self.service.create_transcript(payload, self.user_id))

        self.transcript_repository.get_by_meeting_id.assert_not_called()
        self.session.commit.assert_not_called()

    def test_create_transcript_duplicate_raises_conflict_without_commit(self) -> None:
        meeting = self._meeting()
        self.meeting_repository.get_by_id.return_value = meeting
        self.transcript_repository.get_by_meeting_id.return_value = self._transcript(
            meeting.id
        )
        payload = self.TranscriptBase(meeting_id=str(meeting.id))

        with self.assertRaises(self.ConflictError):
            asyncio.run(self.service.create_transcript(payload, self.user_id))

        self.transcript_repository.create.assert_not_called()
        self.session.commit.assert_not_called()

    def test_get_transcript_and_missing_transcript_do_not_commit(self) -> None:
        meeting = self._meeting()
        transcript = self._transcript(meeting.id)
        self.meeting_repository.get_by_id.return_value = meeting
        self.transcript_repository.get_by_meeting_id.return_value = transcript

        result = asyncio.run(self.service.get_transcript(str(transcript.meeting_id), self.user_id))
        self.assertEqual(result.id, str(transcript.id))
        self.session.commit.assert_not_called()
        self.transcript_repository.get_by_meeting_id.return_value = None
        with self.assertRaises(self.NotFoundError):
            asyncio.run(self.service.get_transcript(str(meeting.id), self.user_id))
        self.session.commit.assert_not_called()

    def test_get_transcript_revision_scopes_by_owned_meeting_and_stable_id(self) -> None:
        meeting = self._meeting()
        transcript = self._transcript(meeting.id)
        self.meeting_repository.get_by_id.return_value = meeting
        self.transcript_repository.get_revision.return_value = transcript

        result = asyncio.run(
            self.service.get_transcript_revision(
                str(meeting.id), transcript.id, self.user_id
            )
        )

        self.assertEqual(result.id, str(transcript.id))
        self.transcript_repository.get_revision.assert_awaited_once_with(
            meeting.id, transcript.id
        )
        self.session.commit.assert_not_called()

    def test_index_source_contains_persisted_transcript_and_meeting_organization(self) -> None:
        meeting = self._meeting()
        transcript = self._transcript(meeting.id)
        self.meeting_repository.get_by_id.return_value = meeting
        self.transcript_repository.get_by_meeting_id.return_value = transcript
        source = asyncio.run(
            self.service.get_transcript_index_source(str(meeting.id), self.user_id)
        )
        self.assertEqual(source.organization_id, meeting.organization_id)
        self.assertEqual(source.transcript.id, str(transcript.id))
        self.assertFalse(hasattr(source, "owner_id"))
        self.session.commit.assert_not_called()

    def test_index_source_enforces_meeting_ownership_and_missing_transcript(self) -> None:
        meeting = self._meeting()
        self.meeting_repository.get_by_id.return_value = meeting
        with self.assertRaises(self.ForbiddenError):
            asyncio.run(self.service.get_transcript_index_source(str(meeting.id), uuid.uuid4()))
        self.transcript_repository.get_by_meeting_id.assert_not_called()
        self.transcript_repository.get_by_meeting_id.return_value = None
        with self.assertRaises(self.NotFoundError):
            asyncio.run(self.service.get_transcript_index_source(str(meeting.id), self.user_id))
        self.session.commit.assert_not_called()

    def test_current_transcript_source_validation_uses_owner_and_returns_only_repository_matches(self) -> None:
        from shared.schemas.transcript_indexing import TranscriptSourceReference

        current = TranscriptSourceReference(
            meeting_id=uuid.uuid4(), transcript_id=uuid.uuid4()
        )
        stale = TranscriptSourceReference(
            meeting_id=current.meeting_id, transcript_id=uuid.uuid4()
        )
        self.transcript_repository.list_current_owned_references.return_value = {
            (current.meeting_id, current.transcript_id)
        }

        response = asyncio.run(
            self.service.validate_current_transcript_sources(
                [current, stale], self.user_id
            )
        )

        self.assertEqual(response.current, [current])
        self.transcript_repository.list_current_owned_references.assert_awaited_once_with(
            self.user_id,
            [(current.meeting_id, current.transcript_id), (stale.meeting_id, stale.transcript_id)],
        )
        self.session.commit.assert_not_called()

    def test_replace_transcript_maps_segments_and_commits_once(self) -> None:
        meeting = self._meeting()
        transcript = self._transcript(meeting.id)
        original_segments = list(transcript.segments)
        updated = self._transcript(transcript.meeting_id)
        updated.segments = [{"index": 1, "text": "Ship next week."}]
        updated.language = "fr"
        self.transcript_repository.get_by_meeting_id.return_value = transcript
        self.meeting_repository.get_by_id.return_value = meeting
        updated.revision_number = transcript.revision_number + 1
        self.transcript_repository.create_revision.return_value = updated
        segments = [self.TranscriptSegment(index=1, text="Ship next week.")]

        result = asyncio.run(
            self.service.replace_transcript(
                str(transcript.meeting_id),
                segments=segments,
                language="fr",
                authenticated_user_id=self.user_id,
            )
        )

        self.transcript_repository.create_revision.assert_awaited_once_with(
            meeting.id,
            segments=[{"index": 1, "speaker": None, "text": "Ship next week.", "start_ms": None, "end_ms": None}],
            language="fr",
        )
        self.assertEqual(transcript.segments, original_segments)
        self.assertEqual(updated.revision_number, 2)
        self.assertEqual(result.language, "fr")
        self.session.commit.assert_awaited_once()

    def test_replace_missing_transcript_does_not_commit(self) -> None:
        meeting = self._meeting()
        self.meeting_repository.get_by_id.return_value = meeting
        self.transcript_repository.get_by_meeting_id.return_value = None

        with self.assertRaises(self.NotFoundError):
            asyncio.run(
                self.service.replace_transcript(
                    str(meeting.id),
                    segments=[],
                    language="en",
                    authenticated_user_id=self.user_id,
                )
            )

        self.transcript_repository.create_revision.assert_not_called()
        self.session.commit.assert_not_called()

    def test_invalid_transcript_uuid_raises_validation_error_without_commit(self) -> None:
        with self.assertRaises(self.AppValidationError):
            asyncio.run(self.service.get_transcript("not-a-uuid", self.user_id))

        self.transcript_repository.get_by_meeting_id.assert_not_called()
        self.session.commit.assert_not_called()

    def test_persistence_errors_propagate_without_commit(self) -> None:
        payload = self.MeetingCreateRequest(
            organization_id=str(uuid.uuid4()),
            title="Planning",
        )
        self.meeting_repository.create.side_effect = RuntimeError("database failed")

        with self.assertRaisesRegex(RuntimeError, "database failed"):
            asyncio.run(self.service.create_meeting(payload, self.user_id))

        self.session.commit.assert_not_called()

    def test_non_owner_is_forbidden_without_commit(self) -> None:
        meeting = self._meeting()
        self.meeting_repository.get_by_id.return_value = meeting

        with self.assertRaises(self.ForbiddenError):
            asyncio.run(self.service.get_meeting(str(meeting.id), uuid.uuid4()))

        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_non_owner_cannot_mutate_meeting_or_transcript(self) -> None:
        meeting = self._meeting()
        transcript = self._transcript(meeting.id)
        intruder_id = uuid.uuid4()
        self.meeting_repository.get_by_id.return_value = meeting

        for operation in (
            lambda: self.service.update_meeting(
                str(meeting.id), self.MeetingUpdate(title="Not allowed"), intruder_id
            ),
            lambda: self.service.update_meeting_status(
                str(meeting.id), self.MeetingStatus.READY, intruder_id
            ),
            lambda: self.service.create_transcript(
                self.TranscriptBase(meeting_id=str(meeting.id)), intruder_id
            ),
            lambda: self.service.get_transcript(str(meeting.id), intruder_id),
            lambda: self.service.replace_transcript(
                str(meeting.id), segments=[], language="en", authenticated_user_id=intruder_id
            ),
        ):
            with self.subTest(operation=operation), self.assertRaises(self.ForbiddenError):
                asyncio.run(operation())

        self.meeting_repository.update.assert_not_called()
        self.meeting_repository.update_status.assert_not_called()
        self.transcript_repository.create.assert_not_called()
        self.transcript_repository.create_revision.assert_not_called()
        self.session.commit.assert_not_called()

    def test_owner_delete_persists_tombstone_and_fences_open_index_jobs(self) -> None:
        meeting = self._meeting()
        self.meeting_repository.get_by_id.return_value = meeting
        transaction_calls = []
        self.transcript_index_job_repository.fence_meeting_jobs.side_effect = (
            lambda *args, **kwargs: transaction_calls.append("fence")
        )
        self.transcript_index_cleanup_job_repository.register_meeting_deleted.side_effect = (
            lambda **kwargs: transaction_calls.append("cleanup_register")
        )
        self.meeting_repository.update.side_effect = (
            lambda _meeting: transaction_calls.append("tombstone_flush")
        )
        self.session.commit.side_effect = lambda: transaction_calls.append("commit")

        asyncio.run(self.service.delete_meeting(str(meeting.id), self.user_id))

        self.assertIsNotNone(meeting.deleted_at)
        self.assertIsNotNone(meeting.deleted_at.utcoffset())
        self.meeting_repository.get_by_id.assert_awaited_once_with(
            meeting.id, for_update=True, include_deleted=True
        )
        self.transcript_index_job_repository.fence_meeting_jobs.assert_awaited_once_with(
            meeting.id, deleted_at=meeting.deleted_at
        )
        self.transcript_index_cleanup_job_repository.register_meeting_deleted.assert_awaited_once()
        self.meeting_repository.update.assert_awaited_once_with(meeting)
        self.session.commit.assert_awaited_once()
        self.assertEqual(
            transaction_calls,
            ["fence", "cleanup_register", "tombstone_flush", "commit"],
        )

    def test_delete_is_idempotent_and_non_owner_cannot_tombstone(self) -> None:
        meeting = self._meeting()
        meeting.deleted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.meeting_repository.get_by_id.return_value = meeting

        asyncio.run(self.service.delete_meeting(str(meeting.id), self.user_id))
        self.meeting_repository.update.assert_not_called()
        self.transcript_index_job_repository.fence_meeting_jobs.assert_not_called()
        self.transcript_index_cleanup_job_repository.register_meeting_deleted.assert_not_called()
        self.session.commit.assert_not_called()

        with self.assertRaises(self.ForbiddenError):
            asyncio.run(self.service.delete_meeting(str(meeting.id), uuid.uuid4()))
        self.meeting_repository.update.assert_not_called()
        self.session.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
