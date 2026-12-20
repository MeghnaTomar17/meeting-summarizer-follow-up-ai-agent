"""Deterministic bounded transcript-work reconciliation tests."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from shared.schemas.transcript_index_cleanup_job import (
    TRANSCRIPT_CLEANUP_GENERATION,
    TranscriptIndexCleanupEnvelope,
)
from shared.schemas.transcript_indexing_job import (
    TRANSCRIPT_INDEX_GENERATION,
    TranscriptIndexingJobEnvelope,
    transcript_indexing_event_id,
)
from shared.schemas.ai_job_envelope import AIProcessingJobEnvelope


BACKEND = Path(__file__).resolve().parents[1]


def _load_meeting_module(module: str):
    service_root = BACKEND / "meeting-service"
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    for service in (
        "gateway-service", "meeting-service", "ai-service", "search-service", "worker-service"
    ):
        path = str(BACKEND / service)
        while path in sys.path:
            sys.path.remove(path)
    sys.path[:0] = [str(service_root), str(BACKEND)]
    return importlib.import_module(module)


def _drive(coroutine):
    try:
        return coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("Mocked reconciliation unexpectedly suspended.")


class TranscriptWorkReconciliationRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.module = _load_meeting_module(
            "app.repositories.transcript_work_reconciliation_repository"
        )
        self.now = datetime(2026, 11, 12, 12, tzinfo=timezone.utc)
        self.session = MagicMock()
        self.session.execute = AsyncMock()
        self.session.scalar = AsyncMock()
        self.session.flush = AsyncMock()
        self.repository = self.module.TranscriptWorkReconciliationRepository(self.session)

    @staticmethod
    def _result(rows=()):
        result = MagicMock()
        result.all.return_value = list(rows)
        return result

    def _index_candidate(self, *, status="pending", age=1):
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEXING_EVENT_TYPE

        owner_id, meeting_id, transcript_id, job_id = (uuid4() for _ in range(4))
        envelope = TranscriptIndexingJobEnvelope(
            event_id=transcript_indexing_event_id(job_id),
            job_id=job_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
        )
        job = SimpleNamespace(
            job_id=job_id,
            meeting_id=meeting_id,
            transcript_id=transcript_id,
            owner_id=owner_id,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
            status=status,
            attempt_count=1,
            max_attempts=3,
            next_attempt_at=self.now - timedelta(seconds=1) if status == "pending" else None,
            last_attempt_at=self.now - timedelta(minutes=1),
            lease_expires_at=self.now - timedelta(seconds=1) if status == "running" else None,
            lease_token=uuid4() if status == "running" else None,
            completed_at=None,
            created_at=self.now - timedelta(seconds=age),
        )
        event = SimpleNamespace(
            id=envelope.event_id,
            job_id=job_id,
            owner_id=owner_id,
            event_type=TRANSCRIPT_INDEXING_EVENT_TYPE,
            payload=envelope.model_dump(mode="json"),
            processing_job_id=None,
            cleanup_job_id=None,
            transcript_index_job_id=job_id,
            status="published",
            published_at=self.now - timedelta(minutes=5),
            available_at=self.now - timedelta(minutes=5),
            lock_token=None,
            locked_until=None,
            last_error_category=None,
            last_error_message=None,
            attempt_count=1,
        )
        return job, event

    def _cleanup_candidate(self, *, age=2, status="running"):
        from shared.schemas.transcript_index_cleanup_job import TRANSCRIPT_CLEANUP_EVENT_TYPE

        owner_id, meeting_id = uuid4(), uuid4()
        envelope = TranscriptIndexCleanupEnvelope.for_meeting(
            owner_id=owner_id,
            meeting_id=meeting_id,
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
        )
        job = SimpleNamespace(
            job_id=envelope.job_id,
            meeting_id=meeting_id,
            transcript_id=None,
            owner_id=owner_id,
            reason="meeting_deleted",
            cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
            schema_version=1,
            status=status,
            attempt_count=1,
            max_attempts=3,
            next_attempt_at=(
                self.now - timedelta(seconds=1) if status == "pending" else None
            ),
            last_attempt_at=self.now - timedelta(minutes=1),
            lease_expires_at=(
                self.now - timedelta(seconds=1) if status == "running" else None
            ),
            lease_token=uuid4() if status == "running" else None,
            completed_at=None,
            created_at=self.now - timedelta(seconds=age),
        )
        event = SimpleNamespace(
            id=envelope.event_id,
            job_id=job.job_id,
            owner_id=owner_id,
            event_type=TRANSCRIPT_CLEANUP_EVENT_TYPE,
            payload=envelope.model_dump(mode="json"),
            processing_job_id=None,
            cleanup_job_id=job.job_id,
            transcript_index_job_id=None,
            status="published",
            published_at=self.now - timedelta(minutes=5),
            available_at=self.now - timedelta(minutes=5),
            lock_token=None,
            locked_until=None,
            last_error_category=None,
            last_error_message=None,
            attempt_count=1,
        )
        return job, event

    def test_retryable_index_failure_reopens_same_event_without_resetting_counts(self):
        job, event = self._index_candidate()
        self.session.execute.side_effect = [self._result([(job, event)]), self._result()]
        result = _drive(self.repository.reconcile_once(now=self.now, batch_size=10))
        self.assertEqual(result.indexing_requeued, 1)
        self.assertEqual(result.outbox_events_repaired, 0)
        self.assertEqual(event.status, "pending")
        self.assertIsNone(event.published_at)
        self.assertEqual(event.id, transcript_indexing_event_id(job.job_id))
        self.assertEqual(event.attempt_count, 1)
        self.assertEqual(job.attempt_count, 1)
        self.assertEqual(job.status, "pending")
        self.assertEqual(self.session.flush.await_count, 1)

    def test_expired_index_lease_is_republished_without_changing_its_fence(self):
        job, event = self._index_candidate(status="running")
        token = job.lease_token
        self.session.execute.side_effect = [self._result([(job, event)]), self._result()]
        result = _drive(self.repository.reconcile_once(now=self.now, batch_size=10))
        self.assertEqual(result.indexing_requeued, 1)
        self.assertEqual(event.status, "pending")
        self.assertEqual(job.status, "running")
        self.assertEqual(job.lease_token, token)

    def test_due_cleanup_retry_republishes_without_resetting_attempts(self):
        job, event = self._cleanup_candidate(status="pending")
        self.session.execute.side_effect = [self._result(), self._result([(job, event)])]
        result = _drive(self.repository.reconcile_once(now=self.now, batch_size=10))
        self.assertEqual(result.cleanup_requeued, 1)
        self.assertEqual(event.status, "pending")
        self.assertEqual(job.status, "pending")
        self.assertEqual(job.attempt_count, 1)

    def test_stale_unclaimed_publication_requires_explicit_cutoff(self):
        job, event = self._index_candidate()
        job.last_attempt_at = None
        job.next_attempt_at = None
        self.session.execute.side_effect = [self._result(), self._result()]
        _drive(self.repository.reconcile_once(now=self.now, batch_size=10))
        self.assertEqual(event.status, "published")
        self.session.reset_mock()
        self.session.execute = AsyncMock(side_effect=[self._result(), self._result([(job, event)]), self._result()])
        result = _drive(self.repository.reconcile_once(
            now=self.now,
            batch_size=10,
            published_before=self.now - timedelta(minutes=10),
        ))
        self.assertEqual(result.indexing_requeued, 1)
        self.assertEqual(event.status, "pending")

    def test_stale_unclaimed_processing_reopens_only_same_published_identity(self):
        owner_id, meeting_id, transcript_id, job_id = (uuid4() for _ in range(4))
        job = SimpleNamespace(
            job_id=job_id, meeting_id=meeting_id, transcript_id=transcript_id,
            owner_id=owner_id, requested_operations=["summary", "tasks"],
            status="queued", attempt_count=0, max_attempts=3,
            started_at=None, last_attempt_at=None, next_attempt_at=None,
            lease_token=None, lease_expires_at=None, created_at=self.now - timedelta(hours=1),
        )
        envelope = AIProcessingJobEnvelope(
            job_id=job_id, meeting_id=meeting_id, transcript_id=transcript_id,
            requested_operations=job.requested_operations,
        )
        event = SimpleNamespace(
            job_id=job_id, processing_job_id=job_id, transcript_index_job_id=None,
            cleanup_job_id=None, owner_id=owner_id, event_type="ai.processing.requested.v1",
            payload=envelope.model_dump(mode="json"), status="published",
            published_at=self.now - timedelta(hours=1), available_at=self.now - timedelta(hours=1),
            lock_token=None, locked_until=None, last_error_category=None, last_error_message=None,
        )
        self.session.execute.side_effect = [self._result([(job, event)]), self._result(), self._result()]
        result = _drive(self.repository.reconcile_once(
            now=self.now, batch_size=5, published_before=self.now - timedelta(minutes=30)
        ))
        self.assertEqual(result.processing_requeued, 1)
        self.assertEqual(result.outbox_events_repaired, 1)
        self.assertEqual(event.status, "pending")
        self.assertIsNone(event.published_at)
        self.assertEqual(job.attempt_count, 0)
        statement = self.session.execute.await_args_list[0].args[0]
        sql = str(statement.compile(dialect=postgresql.dialect())).lower()
        self.assertIn("meetings.deleted_at is null", sql)
        self.assertIn("max(transcripts.revision_number)", sql)
        self.assertIn("skip locked", sql)
        self.assertIn("attempt_count", sql)
        self.assertIn("published_at", sql)

    def test_processing_event_identity_mismatch_fails_closed(self):
        job, event = self._processing_candidate()
        event.owner_id = uuid4()
        with self.assertRaises(ValueError):
            self.module.TranscriptWorkReconciliationRepository._ensure_processing_event(
                job, event, self.now
            )

    def _processing_candidate(self):
        owner_id, meeting_id, transcript_id, job_id = (uuid4() for _ in range(4))
        job = SimpleNamespace(
            job_id=job_id, meeting_id=meeting_id, transcript_id=transcript_id,
            owner_id=owner_id, requested_operations=["summary"],
        )
        envelope = AIProcessingJobEnvelope(
            job_id=job_id, meeting_id=meeting_id, transcript_id=transcript_id,
            requested_operations=job.requested_operations,
        )
        event = SimpleNamespace(
            job_id=job_id, processing_job_id=job_id, transcript_index_job_id=None,
            cleanup_job_id=None, owner_id=owner_id, event_type="ai.processing.requested.v1",
            payload=envelope.model_dump(mode="json"), status="published",
            published_at=self.now, available_at=self.now, lock_token=None, locked_until=None,
            last_error_category=None, last_error_message=None,
        )
        return job, event

    def test_max_attempt_terminal_job_is_marked_failed_not_requeued(self):
        job, event = self._cleanup_candidate(status="running")
        job.attempt_count = job.max_attempts
        self.session.execute.side_effect = [self._result(), self._result([(job, event)])]
        result = _drive(self.repository.reconcile_once(now=self.now, batch_size=10))
        self.assertEqual(result.terminalized, 1)
        self.assertEqual(job.status, "failed")
        self.assertEqual(job.failure_category, "attempts_exhausted")
        self.assertEqual(event.status, "published")

    def test_empty_pass_is_bounded_and_has_no_mutation(self):
        self.session.execute.side_effect = [self._result(), self._result()]
        result = _drive(self.repository.reconcile_once(now=self.now, batch_size=4))
        self.assertEqual(result.examined, 0)
        self.assertEqual(result.indexing_requeued, 0)
        self.assertEqual(result.cleanup_requeued, 0)
        self.assertEqual(self.session.flush.await_count, 1)

    def test_expired_cleanup_lease_reopens_same_scoped_event(self):
        job, event = self._cleanup_candidate()
        self.session.execute.side_effect = [self._result(), self._result([(job, event)])]
        result = _drive(self.repository.reconcile_once(now=self.now, batch_size=10))
        self.assertEqual(result.cleanup_requeued, 1)
        self.assertEqual(event.status, "pending")
        self.assertIsNone(event.published_at)
        expected = TranscriptIndexCleanupEnvelope.for_meeting(
            owner_id=job.owner_id,
            meeting_id=job.meeting_id,
            cleanup_generation=job.cleanup_generation,
        )
        self.assertEqual(event.id, expected.event_id)
        self.assertEqual(job.status, "running")
        self.assertEqual(job.lease_token is not None, True)

    def test_missing_index_event_is_repaired_with_stable_typed_identity(self):
        job, _ = self._index_candidate()
        event = SimpleNamespace(
            id=transcript_indexing_event_id(job.job_id),
            job_id=job.job_id,
            owner_id=job.owner_id,
            event_type="transcript.indexing.requested.v1",
            payload=TranscriptIndexingJobEnvelope(
                event_id=transcript_indexing_event_id(job.job_id),
                job_id=job.job_id,
                meeting_id=job.meeting_id,
                transcript_id=job.transcript_id,
                embedding_generation=TRANSCRIPT_INDEX_GENERATION,
            ).model_dump(mode="json"),
            processing_job_id=None,
            cleanup_job_id=None,
            transcript_index_job_id=job.job_id,
        )
        self.session.execute.side_effect = [
            self._result([(job, None)]), self._result(), MagicMock()
        ]
        self.session.scalar.return_value = event
        result = _drive(self.repository.reconcile_once(now=self.now, batch_size=10))
        self.assertEqual(result.outbox_events_repaired, 1)
        insert_statement = self.session.execute.await_args_list[2].args[0]
        self.assertEqual(insert_statement.table.name, "job_outbox_events")
        self.assertEqual(event.id, transcript_indexing_event_id(job.job_id))

    def test_missing_cleanup_event_is_repaired_from_persisted_cleanup_identity(self):
        from shared.schemas.transcript_index_cleanup_job import TRANSCRIPT_CLEANUP_EVENT_TYPE

        job, _ = self._cleanup_candidate(status="pending")
        expected = TranscriptIndexCleanupEnvelope.for_meeting(
            owner_id=job.owner_id,
            meeting_id=job.meeting_id,
            cleanup_generation=job.cleanup_generation,
        )
        persisted_event = SimpleNamespace(
            id=expected.event_id,
            job_id=job.job_id,
            owner_id=job.owner_id,
            event_type=TRANSCRIPT_CLEANUP_EVENT_TYPE,
            payload=expected.model_dump(mode="json"),
            processing_job_id=None,
            cleanup_job_id=job.job_id,
            transcript_index_job_id=None,
        )
        self.session.execute.side_effect = [
            self._result(), self._result([(job, None)]), MagicMock()
        ]
        self.session.scalar.return_value = persisted_event
        result = _drive(self.repository.reconcile_once(now=self.now, batch_size=10))
        self.assertEqual(result.cleanup_requeued, 1)
        self.assertEqual(result.outbox_events_repaired, 1)
        insert_statement = self.session.execute.await_args_list[2].args[0]
        self.assertEqual(insert_statement.table.name, "job_outbox_events")
        self.assertEqual(persisted_event.id, expected.event_id)

    def test_batch_is_bounded_and_candidate_queries_use_skip_locked(self):
        older_index, older_index_event = self._index_candidate(age=3)
        newer_cleanup, newer_cleanup_event = self._cleanup_candidate(age=1)
        self.session.execute.side_effect = [
            self._result([(older_index, older_index_event)]),
            self._result([(newer_cleanup, newer_cleanup_event)]),
        ]
        result = _drive(self.repository.reconcile_once(now=self.now, batch_size=1))
        self.assertEqual(result.examined, 1)
        self.assertEqual(result.indexing_requeued + result.cleanup_requeued, 1)
        self.assertEqual(older_index_event.status, "pending")
        self.assertEqual(newer_cleanup_event.status, "published")
        for statement in self.session.execute.await_args_list[:2]:
            compiled = statement.args[0].compile(dialect=postgresql.dialect())
            sql = str(compiled).upper()
            self.assertIn("FOR UPDATE OF", sql)
            self.assertIn("SKIP LOCKED", sql)
            self.assertIn("LIMIT", sql)
        self.assertEqual(self.session.flush.await_count, 1)

    def test_terminal_failure_and_stale_source_exclusions_are_in_candidate_sql(self):
        self.session.execute.side_effect = [self._result(), self._result(), self._result()]
        _drive(self.repository.reconcile_once(
            now=self.now,
            batch_size=10,
            published_before=self.now - timedelta(minutes=10),
        ))
        for statement in self.session.execute.await_args_list:
            compiled = statement.args[0].compile(dialect=postgresql.dialect())
            sql = str(compiled).lower()
            self.assertIn("status", sql)
            self.assertIn("published_at", sql)
            self.assertIn("skip locked", sql)
            if "processing_jobs" not in sql:
                self.assertIn("pending", compiled.params.values())
                self.assertIn("running", compiled.params.values())
            else:
                self.assertIn("queued", compiled.params.values())
                self.assertIn("transient_infrastructure", compiled.params.values())
                self.assertIn("processing_jobs.lease_expires_at <=", sql)
                self.assertIn("processing_jobs.attempt_count < processing_jobs.max_attempts", sql)
                self.assertNotIn("failed", compiled.params.values())
            self.assertNotIn("failed", compiled.params.values())
        index_sql = str(
            self.session.execute.await_args_list[0].args[0].compile(
                dialect=postgresql.dialect()
            )
        ).lower()
        self.assertIn("meetings.deleted_at is null", index_sql)
        self.assertIn("max(transcripts.revision_number)", index_sql)

    def test_invalid_batch_or_naive_cutoff_fails_before_query(self):
        for kwargs in (
            {"batch_size": 0},
            {"batch_size": 101},
            {"batch_size": True},
            {"batch_size": 1, "published_before": datetime(2026, 11, 12)},
            {"batch_size": 1, "published_before": self.now + timedelta(seconds=1)},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                _drive(self.repository.reconcile_once(now=self.now, **kwargs))
        self.session.execute.assert_not_awaited()


class TranscriptWorkReconciliationCommandTests(unittest.TestCase):
    def test_command_requires_timezone_on_published_cutoff(self):
        command = _load_meeting_module("app.reconcile_transcript_work_once")
        parsed = command._parse_timestamp("2026-11-12T10:00:00Z")
        self.assertEqual(parsed.utcoffset(), timedelta(0))
        with self.assertRaises(Exception):
            command._parse_timestamp("2026-11-12T10:00:00")

    def test_cli_batch_override_is_parsed_without_starting_services(self):
        command = _load_meeting_module("app.reconcile_transcript_work_once")
        args = command._arguments([
            "--batch-size", "7", "--published-before", "2026-11-12T10:00:00Z"
        ])
        self.assertEqual(args.batch_size, 7)
        self.assertIsNotNone(args.published_before)

    def test_command_reports_bounded_result_and_duration(self):
        from unittest.mock import patch

        command = _load_meeting_module("app.reconcile_transcript_work_once")
        result = SimpleNamespace(
            examined=3,
            indexing_requeued=1,
            cleanup_requeued=2,
            outbox_events_repaired=1,
            terminalized=0,
        )
        output = StringIO()

        def return_result(coroutine):
            coroutine.close()
            return result

        with (
            patch.object(command, "get_settings", return_value=SimpleNamespace(
                outbox_dispatch_batch_size=10
            )),
            patch.object(command.asyncio, "run", side_effect=return_result),
            patch.object(command.time, "perf_counter", side_effect=[10.0, 10.125]),
            patch.object(command.logger, "info") as log_info,
            redirect_stdout(output),
        ):
            status = command.main(["--batch-size", "3"])

        self.assertEqual(status, 0)
        self.assertIn("duration_ms=125.0", output.getvalue())
        fields = log_info.call_args.kwargs["extra"]
        self.assertEqual(fields["examined"], 3)
        self.assertEqual(fields["cleanup_requeued"], 2)
        self.assertEqual(fields["duration_ms"], 125.0)

    def test_command_logs_safe_failure_category_without_exception_message(self):
        from unittest.mock import patch

        command = _load_meeting_module("app.reconcile_transcript_work_once")
        error_output = StringIO()

        def fail_without_running(coroutine):
            coroutine.close()
            raise RuntimeError("secret database URL should not be printed")

        with (
            patch.object(command, "get_settings", return_value=SimpleNamespace(
                outbox_dispatch_batch_size=10
            )),
            patch.object(
                command.asyncio,
                "run",
                side_effect=fail_without_running,
            ),
            patch.object(command.time, "perf_counter", side_effect=[20.0, 20.010]),
            patch.object(command.logger, "error") as log_error,
            redirect_stderr(error_output),
        ):
            status = command.main([])

        self.assertEqual(status, 1)
        self.assertNotIn("secret database URL", error_output.getvalue())
        fields = log_error.call_args.kwargs["extra"]
        self.assertEqual(fields["failure_category"], "reconciliation_failed")
        self.assertEqual(fields["error_type"], "RuntimeError")
        self.assertEqual(fields["duration_ms"], 10.0)


class _AsyncContext:
    def __init__(self, value):
        self.value = value
        self.entered = False
        self.exited = False
        self.exit_args = None

    async def __aenter__(self):
        self.entered = True
        return self.value

    async def __aexit__(self, *_args):
        self.exited = True
        self.exit_args = _args


class TranscriptWorkReconciliationServiceTests(unittest.TestCase):
    def test_one_shot_service_uses_one_transaction_and_closes_session(self):
        module = _load_meeting_module("app.services.transcript_work_reconciliation")
        now = datetime(2026, 11, 12, 12, tzinfo=timezone.utc)
        session = SimpleNamespace()
        session_context = _AsyncContext(session)
        transaction_context = _AsyncContext(None)
        session.begin = MagicMock(return_value=transaction_context)
        result = module.TranscriptWorkReconciliationResult(examined=0)
        repository = SimpleNamespace(
            reconcile_once=AsyncMock(return_value=result)
        )
        service = module.TranscriptWorkReconciliationService(
            lambda: session_context,
            repository_factory=lambda actual: repository,
            clock=lambda: now,
        )
        observed = _drive(service.run_once(batch_size=5))
        self.assertEqual(observed, result)
        repository.reconcile_once.assert_awaited_once_with(
            now=now, batch_size=5, published_before=None
        )
        self.assertTrue(session_context.entered and session_context.exited)
        self.assertTrue(transaction_context.entered and transaction_context.exited)

    def test_one_shot_service_closes_session_and_rolls_back_after_failure(self):
        module = _load_meeting_module("app.services.transcript_work_reconciliation")
        now = datetime(2026, 11, 12, 12, tzinfo=timezone.utc)
        session = SimpleNamespace()
        session_context = _AsyncContext(session)
        transaction_context = _AsyncContext(None)
        session.begin = MagicMock(return_value=transaction_context)
        repository = SimpleNamespace(
            reconcile_once=AsyncMock(side_effect=RuntimeError("safe fixture failure"))
        )
        service = module.TranscriptWorkReconciliationService(
            lambda: session_context,
            repository_factory=lambda actual: repository,
            clock=lambda: now,
        )

        with self.assertRaisesRegex(RuntimeError, "safe fixture failure"):
            _drive(service.run_once(batch_size=5))

        self.assertTrue(session_context.entered and session_context.exited)
        self.assertTrue(transaction_context.entered and transaction_context.exited)
        self.assertEqual(transaction_context.exit_args[0], RuntimeError)


if __name__ == "__main__":
    unittest.main()
