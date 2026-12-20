"""Deterministic tests for the transcript-index job lease lifecycle."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND / "meeting-service"
for path in (str(BACKEND), str(MEETING_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)


def _load_repo():
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    while str(MEETING_ROOT) in sys.path:
        sys.path.remove(str(MEETING_ROOT))
    sys.path.insert(0, str(MEETING_ROOT))
    return importlib.import_module(
        "app.repositories.transcript_index_job_repository"
    )


def _drive(coro):
    try:
        return coro.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("Mock database operation unexpectedly suspended.")


class TranscriptIndexLifecycleTests(unittest.TestCase):
    def setUp(self):
        module = _load_repo()
        self.Repository = module.TranscriptIndexJobRepository
        self.IdentityError = module.TranscriptIndexJobIdentityError
        from shared.database.models.job_outbox_event import JobOutboxEvent
        from shared.database.models.transcript import Transcript
        from shared.database.models.transcript_index_job import TranscriptIndexJobRecord
        from shared.schemas.transcript_indexing_job import (
            TRANSCRIPT_INDEX_GENERATION,
            TranscriptIndexingJobEnvelope,
        )

        self.JobEvent = JobOutboxEvent
        self.Transcript = Transcript
        self.Job = TranscriptIndexJobRecord
        self.generation = TRANSCRIPT_INDEX_GENERATION
        self.owner, self.meeting, self.transcript, self.job, self.event = [uuid4() for _ in range(5)]
        self.now = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
        self.envelope = TranscriptIndexingJobEnvelope(
            event_id=self.event,
            job_id=self.job,
            meeting_id=self.meeting,
            transcript_id=self.transcript,
            embedding_generation=self.generation,
        )

    def _record(self, **overrides):
        values = dict(
            job_id=self.job,
            meeting_id=self.meeting,
            transcript_id=self.transcript,
            owner_id=self.owner,
            embedding_generation=self.generation,
            status="pending",
            attempt_count=0,
            max_attempts=3,
            lease_token=None,
            lease_expires_at=None,
            next_attempt_at=None,
            completed_at=None,
        )
        values.update(overrides)
        return self.Job(**values)

    def _event(self, **overrides):
        values = dict(
            id=self.event,
            job_id=self.job,
            transcript_index_job_id=self.job,
            owner_id=self.owner,
            event_type="transcript.indexing.requested.v1",
            status="pending",
            payload=self.envelope.model_dump(mode="json"),
        )
        values.update(overrides)
        return self.JobEvent(**values)

    def test_claim_binds_persisted_event_owner_source_and_generation(self):
        record = self._record()
        event = self._event()
        source = self.Transcript(
            id=self.transcript, meeting_id=self.meeting, revision_number=2, segments=[], language="en"
        )
        session = MagicMock()
        session.scalar = AsyncMock(side_effect=[record, event, 2, source])
        session.flush = AsyncMock()
        claim = _drive(self.Repository(session).claim(
            envelope=self.envelope, owner_id=self.owner, now=self.now
        ))
        self.assertIsNotNone(claim)
        self.assertEqual(record.status, "running")
        self.assertEqual(record.attempt_count, 1)
        self.assertEqual(record.lease_token, claim.lease_token)
        self.assertGreater(record.lease_expires_at, self.now)
        session.commit.assert_not_called()

    def test_signed_identity_must_match_persisted_owner_and_event(self):
        record = self._record(owner_id=uuid4())
        session = MagicMock()
        session.scalar = AsyncMock(side_effect=[record, self._event()])
        with self.assertRaises(self.IdentityError):
            _drive(self.Repository(session).claim(
                envelope=self.envelope, owner_id=self.owner, now=self.now
            ))

    def test_superseded_source_is_not_claimed(self):
        record = self._record()
        event = self._event()
        old_source = self.Transcript(
            id=self.transcript, meeting_id=self.meeting, revision_number=1, segments=[], language="en"
        )
        session = MagicMock()
        session.scalar = AsyncMock(side_effect=[record, event, 2, old_source])
        session.flush = AsyncMock()
        claim = _drive(self.Repository(session).claim(
            envelope=self.envelope, owner_id=self.owner, now=self.now
        ))
        self.assertIsNone(claim)
        self.assertEqual(record.status, "superseded")
        self.assertIsNone(record.lease_token)

    def test_deleted_meeting_source_is_not_claimed(self):
        record = self._record()
        session = MagicMock()
        # The live-source aggregate and transcript join both return no row
        # after the Meeting tombstone is set.
        session.scalar = AsyncMock(side_effect=[record, self._event(), None, None])
        session.flush = AsyncMock()
        claim = _drive(self.Repository(session).claim(
            envelope=self.envelope, owner_id=self.owner, now=self.now
        ))
        self.assertIsNone(claim)
        self.assertEqual(record.status, "superseded")
        self.assertIsNone(record.lease_token)
        self.assertIsNone(record.lease_expires_at)

    def test_tombstoning_fences_pending_and_running_index_jobs(self):
        session = MagicMock()
        session.execute = AsyncMock(return_value=SimpleNamespace(rowcount=2))
        deleted_at = self.now
        count = _drive(
            self.Repository(session).fence_meeting_jobs(
                self.meeting, deleted_at=deleted_at
            )
        )
        self.assertEqual(count, 2)
        statement = session.execute.await_args.args[0]
        sql = str(statement)
        self.assertIn("status IN", sql)
        self.assertIn(["pending", "running"], statement.compile().params.values())
        self.assertIn("superseded", statement.compile().params.values())
        self.assertIn("lease_token", sql)
        self.assertIn("lease_expires_at", sql)

    def test_expired_lease_can_be_reclaimed_with_a_new_fence_token(self):
        old_token = uuid4()
        record = self._record(
            status="running",
            attempt_count=1,
            lease_token=old_token,
            lease_expires_at=self.now - timedelta(seconds=1),
        )
        event = self._event()
        source = self.Transcript(
            id=self.transcript, meeting_id=self.meeting, revision_number=2, segments=[], language="en"
        )
        session = MagicMock()
        session.scalar = AsyncMock(side_effect=[record, event, 2, source])
        session.flush = AsyncMock()
        claim = _drive(self.Repository(session).claim(
            envelope=self.envelope, owner_id=self.owner, now=self.now
        ))
        self.assertNotEqual(claim.lease_token, old_token)
        self.assertEqual(record.attempt_count, 2)

    def test_expired_and_stale_completion_are_rejected(self):
        session = MagicMock()
        session.scalar = AsyncMock(return_value=None)
        session.flush = AsyncMock()
        accepted = _drive(self.Repository(session).complete(
            job_id=self.job, lease_token=uuid4(), completed_at=self.now
        ))
        self.assertFalse(accepted)
        session.flush.assert_not_awaited()

    def test_current_live_lease_completes_and_old_revision_does_not(self):
        token = uuid4()
        record = self._record(
            status="running", attempt_count=1, lease_token=token,
            lease_expires_at=self.now + timedelta(minutes=5),
        )
        current = self.Transcript(
            id=self.transcript, meeting_id=self.meeting, revision_number=2, segments=[], language="en"
        )
        session = MagicMock()
        session.scalar = AsyncMock(side_effect=[record, 2, current])
        session.flush = AsyncMock()
        done = _drive(self.Repository(session).complete(
            job_id=self.job, lease_token=token, completed_at=self.now
        ))
        self.assertTrue(done)
        self.assertEqual(record.status, "completed")
        self.assertIsNone(record.lease_token)

    def test_retryable_failure_releases_lease_with_bounded_backoff(self):
        token = uuid4()
        record = self._record(status="running", attempt_count=1, lease_token=token,
                              lease_expires_at=self.now + timedelta(minutes=5))
        session = MagicMock()
        session.scalar = AsyncMock(return_value=record)
        session.flush = AsyncMock()
        updated = _drive(self.Repository(session).fail(
            job_id=self.job,
            lease_token=token,
            failed_at=self.now,
            category="search_unavailable",
            retryable=True,
        ))
        self.assertTrue(updated)
        self.assertEqual(record.status, "pending")
        self.assertEqual(record.next_attempt_at, self.now + timedelta(seconds=2))
        self.assertIsNone(record.lease_token)


class TranscriptIndexingRuntimeTests(unittest.TestCase):
    def setUp(self):
        worker_root = BACKEND / "worker-service"
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        for root in (str(MEETING_ROOT), str(worker_root), str(BACKEND)):
            while root in sys.path:
                sys.path.remove(root)
        sys.path[:0] = [str(worker_root), str(BACKEND)]
        from jobs.transcript_indexing_runtime import TranscriptIndexingWorkerRuntime
        from shared.schemas.transcript import TranscriptInDB
        from shared.schemas.transcript_indexing import TranscriptIndexSource
        from shared.schemas.transcript_indexing_job import (
            TRANSCRIPT_INDEX_GENERATION,
            TranscriptIndexingJobEnvelope,
        )

        self.Runtime = TranscriptIndexingWorkerRuntime
        self.now = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
        self.owner, self.meeting, self.transcript, self.job, self.event = [uuid4() for _ in range(5)]
        self.envelope = TranscriptIndexingJobEnvelope(
            event_id=self.event,
            job_id=self.job,
            meeting_id=self.meeting,
            transcript_id=self.transcript,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
        )
        self.source = TranscriptIndexSource(
            transcript=TranscriptInDB(
                meeting_id=str(self.meeting), id=str(self.transcript), segments=[],
                language="en", created_at=self.now, updated_at=self.now,
            ),
            organization_id=uuid4(),
        )

    def _runtime(self, *, status_code=200, complete=True, post_error=None, error_body=None):
        calls = {"sessions": [], "source": [], "search": [], "fail": []}
        record = SimpleNamespace(job_id=self.job, attempt_count=1, max_attempts=3)
        claim = SimpleNamespace(record=record, lease_token=uuid4())

        class Transaction:
            async def __aenter__(self): return None
            async def __aexit__(self, *_): return False

        class Session:
            def begin(self): return Transaction()
            async def __aenter__(self):
                calls["sessions"].append(self)
                return self
            async def __aexit__(self, *_):
                calls["closed"] = calls.get("closed", 0) + 1
                return False

        class Repo:
            async def claim(self, **kwargs):
                calls["claim"] = kwargs
                return claim
            async def complete(self, **kwargs):
                calls["complete"] = kwargs
                return complete
            async def fail(self, **kwargs):
                calls["fail"].append(kwargs)
                return True

        class Engine:
            async def dispose(self): calls["disposed"] = True

        class Provider:
            async def get_source(self, envelope, owner_id):
                calls["source"].append((envelope, owner_id))
                return self_outer.source

        self_outer = self

        class Client:
            async def __aenter__(self): return self
            async def __aexit__(self, *_): return False
            async def post(self, path, *, json, headers):
                calls["search"].append((path, json, headers))
                if post_error is not None:
                    # The request may have reached Search and Qdrant before its
                    # response was lost, so the caller must treat this as retryable.
                    calls["possible_remote_write"] = True
                    raise post_error
                return SimpleNamespace(
                    status_code=status_code,
                    json=lambda: error_body if error_body is not None else {
                        "meeting_id": str(self_outer.meeting),
                        "transcript_id": str(self_outer.transcript),
                        "status": "indexed",
                        "chunk_count": 2,
                    },
                )

        session_factory = lambda: Session()
        settings = SimpleNamespace(
            database_url="postgresql+asyncpg://not-used",
            database_echo=False,
            search_service_url="http://search.invalid",
            background_job_verification_public_key=None,
        )
        runtime = self.Runtime(
            settings,
            repository_factory=lambda _session: Repo(),
            source_provider_factory=lambda _settings: Provider(),
            client_factory=lambda **_kwargs: Client(),
            engine_factory=lambda *_args, **_kwargs: Engine(),
            session_factory_factory=lambda _engine: session_factory,
            clock=lambda: self.now,
        )
        return runtime, calls

    def test_runtime_fetches_trusted_source_posts_signed_identity_and_closes_sessions(self):
        runtime, calls = self._runtime()
        from types import SimpleNamespace
        result = _drive(runtime.execute(self.envelope, self.owner, "opaque-signed-token"))
        self.assertEqual(result["outcome"], "completed")
        self.assertEqual(calls["source"], [(self.envelope, self.owner)])
        self.assertEqual(calls["search"][0][0], "/search/internal/transcript-indexing/jobs")
        self.assertEqual(calls["search"][0][1]["envelope"]["event_id"], str(self.event))
        self.assertEqual(calls["search"][0][2]["Authorization"], "Bearer opaque-signed-token")
        self.assertEqual(calls["closed"], 2)
        self.assertTrue(calls["disposed"])
        self.assertIn("complete", calls)
        self.assertFalse(calls["fail"])

    def test_transient_search_failure_records_retry_and_preserves_one_shot_ids(self):
        runtime, calls = self._runtime(status_code=503)
        result = _drive(runtime.execute(self.envelope, self.owner, "opaque-signed-token"))
        self.assertEqual(result["outcome"], "deferred")
        self.assertEqual(result["retry_after_seconds"], "2")
        self.assertEqual(calls["fail"][0]["job_id"], self.job)
        self.assertEqual(calls["fail"][0]["retryable"], True)
        self.assertEqual(calls["closed"], 2)
        self.assertNotIn("complete", calls)

    def test_authorization_window_failure_is_labelled_but_retried_exactly_like_an_outage(self):
        runtime, calls = self._runtime(
            status_code=503, error_body={"error": {"code": "INDEX_AUTHORIZATION_WINDOW", "message": "x"}})
        result = _drive(runtime.execute(self.envelope, self.owner, "opaque-signed-token"))
        self.assertEqual(result["outcome"], "deferred")
        self.assertEqual(calls["fail"][0]["category"], "authorization_window_exceeded")
        self.assertTrue(calls["fail"][0]["retryable"])
        self.assertNotIn("complete", calls)
        self.assertEqual(calls["closed"], 2)

    def test_other_503_bodies_and_unreadable_bodies_stay_search_unavailable(self):
        for body in ({"error": {"code": "SERVICE_UNAVAILABLE"}}, {"detail": "x"}, ["not", "a", "dict"], None):
            with self.subTest(body=body):
                runtime, calls = self._runtime(status_code=503, error_body=body)
                _drive(runtime.execute(self.envelope, self.owner, "opaque-signed-token"))
                self.assertEqual(calls["fail"][0]["category"], "search_unavailable")
                self.assertTrue(calls["fail"][0]["retryable"])

    def test_search_timeout_after_possible_upsert_is_retryable_not_completed(self):
        import httpx

        runtime, calls = self._runtime(post_error=httpx.ReadTimeout("private endpoint details"))
        result = _drive(runtime.execute(self.envelope, self.owner, "opaque-signed-token"))

        self.assertTrue(calls["possible_remote_write"])
        self.assertEqual(result["outcome"], "deferred")
        self.assertEqual(calls["fail"][0]["category"], "search_unavailable")
        self.assertTrue(calls["fail"][0]["retryable"])
        self.assertNotIn("complete", calls)
        self.assertEqual(calls["closed"], 2)

    def test_search_validation_failure_is_permanent_and_not_completed(self):
        runtime, calls = self._runtime(status_code=422)
        result = _drive(runtime.execute(self.envelope, self.owner, "opaque-signed-token"))

        self.assertEqual(result["outcome"], "failed")
        self.assertEqual(calls["fail"][0]["category"], "indexing_invalid")
        self.assertFalse(calls["fail"][0]["retryable"])
        self.assertNotIn("complete", calls)


if __name__ == "__main__":
    unittest.main()
