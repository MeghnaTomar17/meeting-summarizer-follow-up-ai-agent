"""Deterministic tests for durable transcript-index job registration."""

from __future__ import annotations

import importlib
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from unittest.mock import AsyncMock, MagicMock
from types import SimpleNamespace

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
for path in (BACKEND_ROOT, MEETING_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))


def _load_meeting_types():
    for key in list(sys.modules):
        if key == "app" or key.startswith("app."):
            del sys.modules[key]
    while str(MEETING_ROOT) in sys.path:
        sys.path.remove(str(MEETING_ROOT))
    sys.path.insert(0, str(MEETING_ROOT))
    model = importlib.import_module("shared.database.models.transcript_index_job")
    repo = importlib.import_module("app.repositories.transcript_index_job_repository")
    service = importlib.import_module("app.services.meeting_service")
    return model.TranscriptIndexJobRecord, repo.TranscriptIndexJobRepository, service.MeetingService


def _drive_mocked_coroutine(coroutine):
    """Run a coroutine composed only of immediate AsyncMock operations."""
    try:
        return coroutine.send(None)
    except StopIteration as completed:
        return completed.value
    raise AssertionError("Mocked repository operation unexpectedly suspended.")


class TranscriptIndexJobContractTests(unittest.TestCase):
    def test_envelope_is_strict_and_binds_a_stable_source_generation(self) -> None:
        from shared.schemas.transcript_indexing_job import (
            TRANSCRIPT_INDEX_GENERATION,
            TRANSCRIPT_INDEXING_EVENT_TYPE,
            TranscriptIndexingJobEnvelope,
        )

        job_id, meeting_id, transcript_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        envelope = TranscriptIndexingJobEnvelope(
            event_id=uuid.uuid4(),
            job_id=job_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
        )
        self.assertEqual(envelope.job_id, job_id)
        self.assertEqual(envelope.meeting_id, meeting_id)
        self.assertEqual(envelope.transcript_id, transcript_id)
        self.assertEqual(envelope.embedding_generation, TRANSCRIPT_INDEX_GENERATION)
        self.assertEqual(
            TranscriptIndexingJobEnvelope.model_validate_json(envelope.model_dump_json()),
            envelope,
        )
        self.assertEqual(TRANSCRIPT_INDEXING_EVENT_TYPE, "transcript.indexing.requested.v1")
        with self.assertRaises(ValidationError):
            TranscriptIndexingJobEnvelope.model_validate(
                {**envelope.model_dump(mode="json"), "owner_id": str(uuid.uuid4())}
            )
        with self.assertRaises(ValidationError):
            TranscriptIndexingJobEnvelope(
                event_id=uuid.uuid4(),
                job_id=job_id,
                meeting_id=meeting_id,
                transcript_id=transcript_id,
                embedding_generation="different-model",
            )
        with self.assertRaises(ValidationError):
            TranscriptIndexingJobEnvelope.model_validate(
                {**envelope.model_dump(mode="json"), "event_id": "not-a-uuid"}
            )


class TranscriptIndexJobRegistrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.JobRecord, self.Repository, self.MeetingService = _load_meeting_types()

    def test_job_identity_is_stable_for_revision_and_generation(self) -> None:
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEX_GENERATION
        owner_id, meeting_id, transcript_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        first = self.JobRecord.deterministic_job_id(
            owner_id, meeting_id, transcript_id, TRANSCRIPT_INDEX_GENERATION
        )
        repeated = self.JobRecord.deterministic_job_id(
            owner_id, meeting_id, transcript_id, TRANSCRIPT_INDEX_GENERATION
        )
        other_generation = self.JobRecord.deterministic_job_id(
            owner_id, meeting_id, transcript_id, "other-generation"
        )
        other_owner = self.JobRecord.deterministic_job_id(
            uuid.uuid4(), meeting_id, transcript_id, TRANSCRIPT_INDEX_GENERATION
        )
        self.assertEqual(first, repeated)
        self.assertNotEqual(first, other_generation)
        self.assertNotEqual(first, other_owner)

    def test_index_status_query_binds_owner_meeting_revision_and_generation(self) -> None:
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEX_GENERATION

        owner_id, meeting_id, transcript_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        session = MagicMock()
        expected = SimpleNamespace(status="completed")
        session.scalar = AsyncMock(return_value=expected)
        repository = self.Repository(session)

        result = _drive_mocked_coroutine(repository.status_for_source(
            owner_id=owner_id, meeting_id=meeting_id, transcript_id=transcript_id
        ))

        self.assertIs(result, expected)
        statement = session.scalar.await_args.args[0]
        compiled = statement.compile(dialect=postgresql.dialect())
        self.assertIn("transcript_index_jobs.owner_id", str(compiled))
        self.assertIn("transcript_index_jobs.meeting_id", str(compiled))
        self.assertIn("transcript_index_jobs.transcript_id", str(compiled))
        self.assertIn("transcript_index_jobs.embedding_generation", str(compiled))
        self.assertTrue(
            {owner_id, meeting_id, transcript_id, TRANSCRIPT_INDEX_GENERATION}
            .issubset(set(compiled.params.values()))
        )
        session.commit.assert_not_called()

    def test_processing_status_only_exposes_jobs_bound_to_latest_owner_authorized_revision(self) -> None:
        from shared.schemas.processing_status import MeetingProcessingStatus
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEX_GENERATION

        owner_id, meeting_id = uuid.uuid4(), uuid.uuid4()
        prior_transcript_id, current_transcript_id = uuid.uuid4(), uuid.uuid4()
        now = datetime.now(timezone.utc)
        meeting = SimpleNamespace(id=meeting_id)
        current_transcript = SimpleNamespace(id=current_transcript_id)
        prior_ai_job = SimpleNamespace(
            transcript_id=prior_transcript_id, status="running", updated_at=now, completed_at=None
        )
        current_index_job = SimpleNamespace(status="failed", updated_at=now, completed_at=now)
        meeting_repository = MagicMock()
        meeting_repository.latest_processing_job = AsyncMock(return_value=prior_ai_job)
        transcript_repository = MagicMock()
        transcript_repository.get_by_meeting_id = AsyncMock(return_value=current_transcript)
        index_repository = MagicMock()
        index_repository.status_for_source = AsyncMock(return_value=current_index_job)
        service = self.MeetingService(
            MagicMock(), meeting_repository, transcript_repository,
            transcript_index_job_repository=index_repository,
        )
        service.require_owned_meeting = AsyncMock(return_value=meeting)

        result = _drive_mocked_coroutine(service.get_processing_status(str(meeting_id), owner_id))

        self.assertIsInstance(result, MeetingProcessingStatus)
        service.require_owned_meeting.assert_awaited_once_with(str(meeting_id), owner_id)
        meeting_repository.latest_processing_job.assert_awaited_once_with(meeting_id, owner_id)
        transcript_repository.get_by_meeting_id.assert_awaited_once_with(meeting_id)
        index_repository.status_for_source.assert_awaited_once_with(
            owner_id=owner_id, meeting_id=meeting_id, transcript_id=current_transcript_id
        )
        self.assertIsNone(result.status)
        self.assertIsNone(result.updated_at)
        self.assertEqual(result.indexing_status, "failed")
        self.assertEqual(result.indexing_updated_at, now)
        self.assertEqual(result.indexing_completed_at, now)

        # When the AI job belongs to the current revision, expose its real state.
        meeting_repository.latest_processing_job.return_value = SimpleNamespace(
            transcript_id=current_transcript_id, status="partial", updated_at=now, completed_at=now, result=None
        )
        current_index_job.status = "superseded"
        result = _drive_mocked_coroutine(service.get_processing_status(str(meeting_id), owner_id))
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.indexing_status, "superseded")

    def test_processing_status_stops_before_queries_when_owner_check_fails(self) -> None:
        owner_id, meeting_id = uuid.uuid4(), uuid.uuid4()
        meeting_repository = MagicMock()
        meeting_repository.latest_processing_job = AsyncMock()
        transcript_repository = MagicMock()
        transcript_repository.get_by_meeting_id = AsyncMock()
        service = self.MeetingService(MagicMock(), meeting_repository, transcript_repository)
        service.require_owned_meeting = AsyncMock(side_effect=PermissionError("not owner"))

        with self.assertRaisesRegex(PermissionError, "not owner"):
            _drive_mocked_coroutine(service.get_processing_status(str(meeting_id), owner_id))

        meeting_repository.latest_processing_job.assert_not_awaited()
        transcript_repository.get_by_meeting_id.assert_not_awaited()

    def test_processing_status_old_response_fields_remain_valid(self) -> None:
        from shared.schemas.processing_status import MeetingProcessingStatus

        status = MeetingProcessingStatus(meeting_id=uuid.uuid4(), status="completed")
        self.assertIsNone(status.indexing_status)
        self.assertIsNone(status.indexing_updated_at)
        self.assertIsNone(status.indexing_completed_at)

    def test_atomic_submission_registers_current_revision_and_processing_work_in_one_transaction(self) -> None:
        from shared.database.models.job_outbox_event import JobOutboxEvent
        from shared.database.models.processing_job import ProcessingJobRecord
        from shared.database.models.organization_membership import OrganizationRole
        from shared.schemas.meeting_submission import MeetingSubmissionRequest
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEX_GENERATION

        events: list[object] = []

        class TransactionContext:
            async def __aenter__(self):
                events.append("transaction-enter")
                return self

            async def __aexit__(self, exc_type, exc, traceback):
                events.append(("transaction-exit", exc_type))
                return False

        owner_id, organization_id = uuid.uuid4(), uuid.uuid4()
        session = MagicMock()
        session.begin = MagicMock(return_value=TransactionContext())
        session.add = MagicMock(side_effect=lambda record: events.append(("add", record)))
        session.flush = AsyncMock(side_effect=lambda: events.append("flush"))
        meeting_repository = MagicMock()
        transcript_repository = MagicMock()
        index_repository = MagicMock()
        organization_repository = MagicMock()
        organization_repository.get_role = AsyncMock(return_value=OrganizationRole.OWNER)

        async def create_meeting(record):
            events.append(("meeting-create", record))
            return record

        async def create_transcript(record):
            events.append(("transcript-create", record))
            return record

        async def register_index(**kwargs):
            events.append(("index-register", kwargs))

        meeting_repository.create = AsyncMock(side_effect=create_meeting)
        transcript_repository.create = AsyncMock(side_effect=create_transcript)
        index_repository.register_for_revision = AsyncMock(side_effect=register_index)
        service = self.MeetingService(
            session, meeting_repository, transcript_repository,
            organization_repository=organization_repository,
            transcript_index_job_repository=index_repository,
        )
        service._submission_repository.claim = AsyncMock(return_value=(uuid.uuid4(), None))
        service._submission_repository.complete = AsyncMock(
            side_effect=lambda *args, **kwargs: events.append(("idempotency-complete", kwargs))
        )
        payload = MeetingSubmissionRequest(
            meeting={"organization_id": str(organization_id), "title": "Offline contract"},
            transcript={"language": "en", "segments": [{"index": 0, "text": "Review release"}]},
            requested_operations=["summary"],
        )

        receipt = _drive_mocked_coroutine(service.submit_meeting(payload, owner_id, "offline-key"))

        self.assertEqual(session.begin.call_count, 1)
        self.assertEqual(events[0], "transaction-enter")
        self.assertEqual(events[-1], ("transaction-exit", None))
        meeting = next(entry[1] for entry in events if isinstance(entry, tuple) and entry[0] == "meeting-create")
        transcript = next(entry[1] for entry in events if isinstance(entry, tuple) and entry[0] == "transcript-create")
        index_event = next(entry for entry in events if isinstance(entry, tuple) and entry[0] == "index-register")
        records = [entry[1] for entry in events if isinstance(entry, tuple) and entry[0] == "add"]
        ai_job = next(record for record in records if isinstance(record, ProcessingJobRecord))
        outbox = next(record for record in records if isinstance(record, JobOutboxEvent))
        self.assertEqual(transcript.meeting_id, meeting.id)
        self.assertEqual(index_event[1]["transcript_id"], transcript.id)
        self.assertEqual(index_event[1]["embedding_generation"], TRANSCRIPT_INDEX_GENERATION)
        self.assertEqual(ai_job.transcript_id, transcript.id)
        self.assertEqual(outbox.job_id, ai_job.job_id)
        self.assertEqual(outbox.payload["transcript_id"], str(transcript.id))
        self.assertEqual(receipt.meeting_id, meeting.id)
        self.assertEqual(receipt.transcript_id, transcript.id)
        self.assertLess(events.index(index_event), events.index(("add", ai_job)))
        self.assertIsNone(events[-1][1])

    def test_repository_uses_conflict_safe_registration_and_owner_bound_identity(self) -> None:
        from shared.schemas.transcript_indexing_job import (
            TRANSCRIPT_INDEX_GENERATION,
            TranscriptIndexingJobEnvelope,
            transcript_indexing_event_id,
        )
        owner_id, meeting_id, transcript_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        job_id = self.JobRecord.deterministic_job_id(
            owner_id, meeting_id, transcript_id, TRANSCRIPT_INDEX_GENERATION
        )
        event_id = transcript_indexing_event_id(job_id)
        record = self.JobRecord(
            job_id=job_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            owner_id=owner_id,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
            status="pending",
            attempt_count=0,
            max_attempts=3,
        )
        session = MagicMock()
        session.execute = AsyncMock()
        session.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: []))
        event = MagicMock(
            id=event_id,
            owner_id=owner_id,
            event_type="transcript.indexing.requested.v1",
            payload=TranscriptIndexingJobEnvelope(
                event_id=event_id,
                job_id=job_id,
                meeting_id=meeting_id,
                transcript_id=transcript_id,
                embedding_generation=TRANSCRIPT_INDEX_GENERATION,
            ).model_dump(mode="json"),
        )
        session.scalar = AsyncMock(side_effect=[record, event])
        repository = self.Repository(session)

        result = _drive_mocked_coroutine(
            repository.register_for_revision(
                owner_id=owner_id,
                meeting_id=meeting_id,
                transcript_id=transcript_id,
                revision_number=3,
                embedding_generation=TRANSCRIPT_INDEX_GENERATION,
            )
        )

        self.assertIs(result, record)
        self.assertEqual(session.execute.await_count, 3)
        insert_statement = session.execute.await_args_list[2].args[0]
        self.assertIn("ON CONFLICT", str(insert_statement.compile(dialect=postgresql.dialect())))
        session.commit.assert_not_called()

    def test_new_revision_registers_cleanup_for_superseded_sources_in_same_session(self) -> None:
        from shared.schemas.transcript_indexing_job import (
            TRANSCRIPT_INDEX_GENERATION,
            TranscriptIndexingJobEnvelope,
            transcript_indexing_event_id,
        )
        from shared.schemas.transcript_index_cleanup_job import TRANSCRIPT_CLEANUP_GENERATION

        owner_id, meeting_id = uuid.uuid4(), uuid.uuid4()
        old_transcript_id, transcript_id = uuid.uuid4(), uuid.uuid4()
        record_id = self.JobRecord.deterministic_job_id(
            owner_id, meeting_id, transcript_id, TRANSCRIPT_INDEX_GENERATION
        )
        event_id = transcript_indexing_event_id(record_id)
        record = self.JobRecord(
            job_id=record_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            owner_id=owner_id,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
            status="pending",
            attempt_count=0,
            max_attempts=3,
        )
        envelope = TranscriptIndexingJobEnvelope(
            event_id=event_id,
            job_id=record_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
        )
        event = SimpleNamespace(
            id=event_id,
            job_id=record_id,
            transcript_index_job_id=record_id,
            owner_id=owner_id,
            event_type="transcript.indexing.requested.v1",
            payload=envelope.model_dump(mode="json"),
        )
        session = MagicMock()
        session.execute = AsyncMock()
        session.scalars = AsyncMock(
            return_value=SimpleNamespace(
                all=lambda: [SimpleNamespace(id=old_transcript_id)]
            )
        )
        session.scalar = AsyncMock(side_effect=[record, event])
        cleanup_repository = MagicMock()
        cleanup_repository.register_revision_superseded = AsyncMock()
        repository = self.Repository(session, cleanup_repository=cleanup_repository)

        _drive_mocked_coroutine(
            repository.register_for_revision(
                owner_id=owner_id,
                meeting_id=meeting_id,
                transcript_id=transcript_id,
                revision_number=2,
                embedding_generation=TRANSCRIPT_INDEX_GENERATION,
            )
        )

        cleanup_repository.register_revision_superseded.assert_awaited_once_with(
            owner_id=owner_id,
            meeting_id=meeting_id,
            transcript_id=old_transcript_id,
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        session.commit.assert_not_called()

    def test_repository_rejects_conflicting_owner_for_existing_source_generation(self) -> None:
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEX_GENERATION
        owner_id, meeting_id, transcript_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        record = self.JobRecord(
            job_id=self.JobRecord.deterministic_job_id(
                uuid.uuid4(), meeting_id, transcript_id, TRANSCRIPT_INDEX_GENERATION
            ),
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            owner_id=uuid.uuid4(),
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
            status="pending",
            attempt_count=0,
            max_attempts=3,
        )
        session = MagicMock()
        session.execute = AsyncMock()
        session.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: []))
        session.scalar = AsyncMock(return_value=record)
        repository = self.Repository(session)

        with self.assertRaisesRegex(ValueError, "conflicts with persisted ownership"):
            _drive_mocked_coroutine(
                repository.register_for_revision(
                    owner_id=owner_id,
                    meeting_id=meeting_id,
                    transcript_id=transcript_id,
                    revision_number=3,
                    embedding_generation=TRANSCRIPT_INDEX_GENERATION,
                )
            )
        session.commit.assert_not_called()

    def test_create_transcript_registers_index_job_in_same_session_before_commit(self) -> None:
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEX_GENERATION

        session = MagicMock()
        session.commit = AsyncMock()
        meeting_repo = MagicMock()
        transcript_repo = MagicMock()
        membership_repo = MagicMock()
        index_repo = MagicMock()
        meeting = MagicMock(id=uuid.uuid4(), created_by=uuid.uuid4(), timezone_name=None)
        created = MagicMock(
            id=uuid.uuid4(),
            meeting_id=meeting.id,
            revision_number=1,
            segments=[{"index": 0, "text": "Prepare release notes."}],
            language="en",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        meeting_repo.get_by_id = AsyncMock(return_value=meeting)
        transcript_repo.get_by_meeting_id = AsyncMock(return_value=None)
        transcript_repo.create = AsyncMock(return_value=created)
        index_repo.register_for_revision = AsyncMock()
        owner_id = meeting.created_by
        service = self.MeetingService(
            session,
            meeting_repo,
            transcript_repo,
            membership_repo,
            transcript_index_job_repository=index_repo,
        )
        payload = importlib.import_module("shared.schemas.transcript").TranscriptBase(
            meeting_id=str(meeting.id),
            segments=[{"index": 0, "text": "Prepare release notes."}],
            language="en",
        )

        _drive_mocked_coroutine(service.create_transcript(payload, owner_id))

        index_repo.register_for_revision.assert_awaited_once_with(
            owner_id=owner_id,
            meeting_id=meeting.id,
            transcript_id=created.id,
            revision_number=1,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
        )
        session.commit.assert_awaited_once()

    def test_replacement_registers_new_revision_and_supersedes_previous_generation(self) -> None:
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEX_GENERATION
        from shared.schemas.transcript import TranscriptSegment

        session = MagicMock()
        session.commit = AsyncMock()
        meeting_repo = MagicMock()
        transcript_repo = MagicMock()
        membership_repo = MagicMock()
        index_repo = MagicMock()
        meeting = MagicMock(id=uuid.uuid4(), created_by=uuid.uuid4(), timezone_name=None)
        old_transcript = MagicMock(id=uuid.uuid4(), meeting_id=meeting.id)
        new_transcript = MagicMock(
            id=uuid.uuid4(),
            meeting_id=meeting.id,
            revision_number=2,
            segments=[{"index": 0, "text": "Updated release plan."}],
            language="en",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        meeting_repo.get_by_id = AsyncMock(return_value=meeting)
        transcript_repo.get_by_meeting_id = AsyncMock(return_value=old_transcript)
        transcript_repo.create_revision = AsyncMock(return_value=new_transcript)
        index_repo.register_for_revision = AsyncMock()
        service = self.MeetingService(
            session,
            meeting_repo,
            transcript_repo,
            membership_repo,
            transcript_index_job_repository=index_repo,
        )

        _drive_mocked_coroutine(
            service.replace_transcript(
                str(meeting.id),
                segments=[TranscriptSegment(index=0, text="Updated release plan.")],
                language="en",
                authenticated_user_id=meeting.created_by,
            )
        )

        index_repo.register_for_revision.assert_awaited_once_with(
            owner_id=meeting.created_by,
            meeting_id=meeting.id,
            transcript_id=new_transcript.id,
            revision_number=2,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
        )
        session.commit.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
