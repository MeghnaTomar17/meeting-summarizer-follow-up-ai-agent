"""Deterministic contracts for durable transcript-index cleanup work."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4
from pathlib import Path
import importlib
import sys

from shared.schemas.transcript_index_cleanup_job import (
    TRANSCRIPT_CLEANUP_GENERATION,
    TranscriptIndexCleanupEnvelope,
    TranscriptIndexCleanupReason,
)


class TranscriptIndexCleanupContractTests(unittest.TestCase):
    def test_meeting_cleanup_has_stable_identity_and_no_owner_assertion(self):
        owner_id, meeting_id = uuid4(), uuid4()
        first = TranscriptIndexCleanupEnvelope.for_meeting(
            owner_id=owner_id,
            meeting_id=meeting_id,
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        repeated = TranscriptIndexCleanupEnvelope.for_meeting(
            owner_id=owner_id,
            meeting_id=meeting_id,
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        self.assertEqual(first, repeated)
        self.assertIsNone(first.transcript_id)
        self.assertEqual(first.reason, TranscriptIndexCleanupReason.MEETING_DELETED)
        self.assertNotIn("owner_id", first.model_fields)

    def test_revision_cleanup_is_exactly_revision_scoped(self):
        owner_id, meeting_id, transcript_id = uuid4(), uuid4(), uuid4()
        envelope = TranscriptIndexCleanupEnvelope.for_revision(
            owner_id=owner_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        self.assertEqual(envelope.reason, TranscriptIndexCleanupReason.REVISION_SUPERSEDED)
        self.assertEqual(envelope.transcript_id, transcript_id)
        self.assertNotEqual(
            envelope.job_id,
            TranscriptIndexCleanupEnvelope.for_meeting(
                owner_id=owner_id,
                meeting_id=meeting_id,
                cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
            ).job_id,
        )

    def test_reason_and_revision_scope_must_agree(self):
        with self.assertRaises(ValueError):
            TranscriptIndexCleanupEnvelope(
                event_id=uuid4(),
                job_id=uuid4(),
                meeting_id=uuid4(),
                transcript_id=None,
                reason=TranscriptIndexCleanupReason.REVISION_SUPERSEDED,
                cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
            )

    def test_payload_rejects_untrusted_owner_and_unknown_fields(self):
        with self.assertRaises(ValueError):
            TranscriptIndexCleanupEnvelope.model_validate(
                {
                    "event_id": str(uuid4()),
                    "job_id": str(uuid4()),
                    "meeting_id": str(uuid4()),
                    "transcript_id": None,
                    "reason": "meeting_deleted",
                    "cleanup_generation": TRANSCRIPT_CLEANUP_GENERATION,
                    "owner_id": str(uuid4()),
                }
            )

    def test_contract_rejects_unregistered_cleanup_generation(self):
        envelope = TranscriptIndexCleanupEnvelope.for_meeting(
            owner_id=uuid4(),
            meeting_id=uuid4(),
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        with self.assertRaisesRegex(ValueError, "Unsupported transcript cleanup generation"):
            TranscriptIndexCleanupEnvelope.model_validate(
                {**envelope.model_dump(), "cleanup_generation": "other-generation"}
            )


def _load_cleanup_repository():
    backend = Path(__file__).resolve().parents[1]
    meeting_root = backend / "meeting-service"
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    while str(meeting_root) in sys.path:
        sys.path.remove(str(meeting_root))
    sys.path.insert(0, str(meeting_root))
    return importlib.import_module(
        "app.repositories.transcript_index_cleanup_job_repository"
    )


class TranscriptIndexCleanupRepositoryTests(unittest.TestCase):
    def test_meeting_registration_resolves_owner_from_persisted_tombstone(self):
        module = _load_cleanup_repository()
        owner_id, meeting_id = uuid4(), uuid4()
        envelope = TranscriptIndexCleanupEnvelope.for_meeting(
            owner_id=owner_id,
            meeting_id=meeting_id,
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        meeting = SimpleNamespace(
            id=meeting_id, created_by=owner_id,
            deleted_at=datetime(2026, 11, 11, tzinfo=timezone.utc),
        )
        record = SimpleNamespace(
            job_id=envelope.job_id, meeting_id=meeting_id, transcript_id=None,
            owner_id=owner_id, reason=envelope.reason.value,
            cleanup_generation=envelope.cleanup_generation, schema_version=1,
        )
        event = SimpleNamespace(
            id=envelope.event_id, job_id=envelope.job_id,
            cleanup_job_id=envelope.job_id, owner_id=owner_id,
            event_type="transcript.index.cleanup.requested.v1",
            payload=envelope.model_dump(mode="json"),
        )
        session = MagicMock()
        session.execute = AsyncMock()
        session.scalar = AsyncMock(side_effect=[meeting, record, event])
        repository = module.TranscriptIndexCleanupJobRepository(session)

        result = _drive(
            repository.register_meeting_deleted(
                owner_id=owner_id,
                meeting_id=meeting_id,
                cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
            )
        )

        self.assertIs(result, record)
        self.assertEqual(session.scalar.await_count, 3)
        self.assertEqual(session.execute.await_count, 2)

    def test_meeting_cleanup_registration_rejects_wrong_owner_before_writes(self):
        module = _load_cleanup_repository()
        meeting = SimpleNamespace(
            id=uuid4(), created_by=uuid4(),
            deleted_at=datetime(2026, 11, 11, tzinfo=timezone.utc),
        )
        session = MagicMock()
        session.execute = AsyncMock()
        session.scalar = AsyncMock(return_value=meeting)
        repository = module.TranscriptIndexCleanupJobRepository(session)

        with self.assertRaises(module.TranscriptIndexCleanupIdentityError):
            _drive(
                repository.register_meeting_deleted(
                    owner_id=uuid4(),
                    meeting_id=meeting.id,
                    cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
                )
            )

        session.execute.assert_not_awaited()

    def test_registration_creates_typed_ownerless_event_without_committing(self):
        module = _load_cleanup_repository()
        from shared.database.models.job_outbox_event import JobOutboxEvent
        from shared.database.models.transcript_index_cleanup_job import (
            TranscriptIndexCleanupJobRecord,
        )

        owner_id, meeting_id = uuid4(), uuid4()
        envelope = TranscriptIndexCleanupEnvelope.for_meeting(
            owner_id=owner_id,
            meeting_id=meeting_id,
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        record = SimpleNamespace(
            job_id=envelope.job_id,
            meeting_id=meeting_id,
            transcript_id=None,
            owner_id=owner_id,
            reason=envelope.reason.value,
            cleanup_generation=envelope.cleanup_generation,
            schema_version=1,
        )
        event = SimpleNamespace(
            id=envelope.event_id,
            job_id=envelope.job_id,
            cleanup_job_id=envelope.job_id,
            owner_id=owner_id,
            event_type="transcript.index.cleanup.requested.v1",
            payload=envelope.model_dump(mode="json"),
        )
        session = MagicMock()
        session.execute = AsyncMock()
        session.scalar = AsyncMock(side_effect=[record, event])
        repository = module.TranscriptIndexCleanupJobRepository(session)

        result = _drive(
            repository._register(
                meeting=SimpleNamespace(id=meeting_id),
                owner_id=owner_id,
                envelope=envelope,
            )
        )

        self.assertIs(result, record)
        first_insert = session.execute.await_args_list[0].args[0]
        second_insert = session.execute.await_args_list[1].args[0]
        self.assertIn("ON CONFLICT", str(first_insert))
        self.assertIsInstance(first_insert.table, type(TranscriptIndexCleanupJobRecord.__table__))
        self.assertIsInstance(second_insert.table, type(JobOutboxEvent.__table__))
        self.assertEqual(
            second_insert.compile().params["payload"], envelope.model_dump(mode="json")
        )
        self.assertNotIn("owner_id", envelope.model_dump())
        session.commit.assert_not_called()

    def test_stale_or_expired_lease_cannot_complete_cleanup(self):
        module = _load_cleanup_repository()
        session = MagicMock()
        session.scalar = AsyncMock(return_value=None)
        repository = module.TranscriptIndexCleanupJobRepository(session)
        now = datetime(2026, 11, 11, tzinfo=timezone.utc)

        completed = _drive(
            repository.complete(job_id=uuid4(), lease_token=uuid4(), completed_at=now)
        )

        self.assertFalse(completed)
        sql = str(session.scalar.await_args.args[0].compile())
        self.assertIn("lease_token", sql)
        self.assertIn("lease_expires_at", sql)

    def test_transient_failure_uses_bounded_retry_and_clears_lease(self):
        module = _load_cleanup_repository()
        record = SimpleNamespace(
            status="running",
            attempt_count=1,
            max_attempts=3,
            failure_category=None,
            failure_message=None,
            lease_token=uuid4(),
            lease_expires_at=datetime(2026, 11, 11, 1, tzinfo=timezone.utc),
            completed_at=None,
            next_attempt_at=None,
        )
        session = MagicMock()
        session.scalar = AsyncMock(return_value=record)
        session.flush = AsyncMock()
        repository = module.TranscriptIndexCleanupJobRepository(session)
        failed_at = datetime(2026, 11, 11, tzinfo=timezone.utc)

        succeeded = _drive(
            repository.fail(
                job_id=uuid4(), lease_token=record.lease_token,
                failed_at=failed_at, category="search_unavailable", retryable=True,
            )
        )

        self.assertTrue(succeeded)
        self.assertEqual(record.status, "pending")
        self.assertEqual(record.next_attempt_at, failed_at + timedelta(seconds=2))
        self.assertIsNone(record.lease_token)
        self.assertIsNone(record.lease_expires_at)

    def test_worker_claim_defers_until_outbox_publication_is_committed(self):
        module = _load_cleanup_repository()
        owner_id, meeting_id, transcript_id = uuid4(), uuid4(), uuid4()
        envelope = TranscriptIndexCleanupEnvelope.for_revision(
            owner_id=owner_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        record = SimpleNamespace(
            job_id=envelope.job_id,
            owner_id=owner_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            reason=envelope.reason.value,
            cleanup_generation=envelope.cleanup_generation,
            schema_version=envelope.schema_version,
        )
        event = SimpleNamespace(
            payload=envelope.model_dump(mode="json"),
            status="pending",
        )
        session = MagicMock()
        session.scalar = AsyncMock(side_effect=[record, event])
        repository = module.TranscriptIndexCleanupJobRepository(session)
        deferred = _drive(repository.claim(
            envelope=envelope,
            owner_id=owner_id,
            now=datetime(2026, 11, 11, tzinfo=timezone.utc),
            lease_token=uuid4(),
        ))
        self.assertEqual(deferred.retry_after_seconds, 2.0)
        self.assertEqual(session.scalar.await_count, 2)
        session.flush.assert_not_called()

    def test_claim_uses_persisted_owner_source_and_assigns_fenced_lease(self):
        module = _load_cleanup_repository()
        owner_id, meeting_id, transcript_id = uuid4(), uuid4(), uuid4()
        now = datetime(2026, 11, 11, tzinfo=timezone.utc)
        envelope = TranscriptIndexCleanupEnvelope.for_revision(
            owner_id=owner_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        record = SimpleNamespace(
            job_id=envelope.job_id,
            owner_id=owner_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            reason=envelope.reason.value,
            cleanup_generation=envelope.cleanup_generation,
            schema_version=envelope.schema_version,
            status="pending",
            attempt_count=0,
            max_attempts=3,
            next_attempt_at=None,
            lease_expires_at=None,
            lease_token=None,
            started_at=None,
            last_attempt_at=None,
            completed_at=None,
        )
        event = SimpleNamespace(
            payload=envelope.model_dump(mode="json"),
            status="published",
        )
        meeting = SimpleNamespace(created_by=owner_id, deleted_at=None)
        source = SimpleNamespace(meeting_id=meeting_id, revision_number=1)
        session = MagicMock()
        session.scalar = AsyncMock(side_effect=[record, event, meeting, source, 2])
        session.flush = AsyncMock()
        repository = module.TranscriptIndexCleanupJobRepository(session)
        token = uuid4()
        claim = _drive(repository.claim(
            envelope=envelope,
            owner_id=owner_id,
            now=now,
            lease_token=token,
        ))
        self.assertIsInstance(claim, module.TranscriptIndexCleanupClaim)
        self.assertEqual(claim.record.lease_token, token)
        self.assertEqual(claim.record.status, "running")
        self.assertEqual(claim.record.attempt_count, 1)
        session.flush.assert_awaited_once()


def _drive(coroutine):
    try:
        return coroutine.send(None)
    except StopIteration as completed:
        return completed.value
    raise AssertionError("Mock cleanup repository unexpectedly suspended.")

if __name__ == "__main__":
    unittest.main()
