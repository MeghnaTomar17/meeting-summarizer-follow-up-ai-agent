"""Gate G (IMP-08): embedding must not outlive the signed indexing authorization."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SEARCH_ROOT = BACKEND_ROOT / "search-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from shared.schemas.transcript_indexing_job import (  # noqa: E402
    TRANSCRIPT_INDEX_GENERATION,
    TranscriptIndexingJobEnvelope,
)
from shared.security.transcript_indexing_authorization import (  # noqa: E402
    authorization_seconds_remaining,
    issue_transcript_indexing_authorization,
    verify_transcript_indexing_authorization,
)


def _keys():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    public = key.public_key().public_bytes(serialization.Encoding.PEM,
                                           serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return private, public


def _envelope():
    return TranscriptIndexingJobEnvelope(
        event_id=uuid.uuid4(), job_id=uuid.uuid4(), meeting_id=uuid.uuid4(), transcript_id=uuid.uuid4(),
        schema_version=1, embedding_generation=TRANSCRIPT_INDEX_GENERATION)


class AuthorizationExpiryTests(unittest.TestCase):
    def test_remaining_time_is_read_from_a_verified_token_and_never_exceeds_the_cap(self) -> None:
        private, public = _keys()
        envelope = _envelope()
        token = issue_transcript_indexing_authorization(envelope, uuid.uuid4(), private_key=private)
        verify_transcript_indexing_authorization(token, envelope, public_key=public)
        remaining = authorization_seconds_remaining(token)
        self.assertTrue(100 < remaining <= 120)  # the hard 120 s cap is unchanged

    def test_garbage_has_no_remaining_time(self) -> None:
        for value in ("", "not-a-jwt", "a.b.c"):
            self.assertIsNone(authorization_seconds_remaining(value))

    def test_the_ttl_cap_and_verification_rules_are_not_relaxed(self) -> None:
        private, public = _keys()
        envelope = _envelope()
        from shared.security.transcript_indexing_authorization import TranscriptIndexingAuthorizationError
        with self.assertRaises(TranscriptIndexingAuthorizationError):
            issue_transcript_indexing_authorization(envelope, uuid.uuid4(), private_key=private, expires_seconds=121)
        token = issue_transcript_indexing_authorization(envelope, uuid.uuid4(), private_key=private, expires_seconds=1)
        import time
        time.sleep(2.2)
        with self.assertRaises(TranscriptIndexingAuthorizationError):
            verify_transcript_indexing_authorization(token, envelope, public_key=public)  # expired: rejected


def _load():
    for name in list(sys.modules):
        if name == "app" or name.startswith(("app.", "indexing", "retrieval", "chunking", "embeddings", "vectorstore")):
            del sys.modules[name]
    while str(SEARCH_ROOT) in sys.path:
        sys.path.remove(str(SEARCH_ROOT))
    sys.path.insert(0, str(SEARCH_ROOT))
    service_module = importlib.import_module("indexing.service")
    errors = importlib.import_module("retrieval.errors")
    return service_module, errors


class EmbeddingDeadlineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.service_module, self.errors = _load()
        from shared.schemas.transcript import TranscriptInDB, TranscriptSegment
        from shared.schemas.transcript_indexing import TranscriptIndexSource

        self.meeting, self.transcript, self.owner = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        now = datetime.now(timezone.utc)
        self.source = TranscriptIndexSource(
            transcript=TranscriptInDB(
                id=str(self.transcript), meeting_id=str(self.meeting),
                segments=[TranscriptSegment(index=0, speaker="A", text="hello there")],
                language="en", created_at=now, updated_at=now),
            organization_id=uuid.uuid4())

    def _service(self, prepare):
        service = self.service_module.TranscriptIndexingService.__new__(self.service_module.TranscriptIndexingService)
        service._pipeline = SimpleNamespace(prepare=prepare)
        service._repository = MagicMock(
            initialize_collection=AsyncMock(), upsert_transcript_batch=AsyncMock(), delete_transcript=AsyncMock())
        service._embedding_service = MagicMock()
        return service

    async def test_a_slow_embedding_is_stopped_before_any_write_with_a_distinct_error(self) -> None:
        async def slow(*_a, **_k):
            await asyncio.sleep(5)
        service = self._service(slow)
        check = AsyncMock(return_value=True)
        with self.assertRaises(self.errors.IndexingAuthorizationWindowError) as raised:
            await asyncio.wait_for(service.index(self.source, meeting_id=self.meeting, owner_id=self.owner,
                                                 source_eligibility_check=check,
                                                 embedding_deadline_seconds=0.05), timeout=2)
        self.assertEqual(raised.exception.code, "INDEX_AUTHORIZATION_WINDOW")
        service._repository.upsert_transcript_batch.assert_not_awaited()
        service._repository.delete_transcript.assert_not_awaited()
        self.assertEqual(check.await_count, 1)  # only the pre-embedding check ran

    async def test_an_already_spent_window_never_starts_embedding(self) -> None:
        prepare = AsyncMock()
        service = self._service(prepare)
        for remaining in (0, -3.5):
            with self.subTest(remaining=remaining), self.assertRaises(self.errors.IndexingAuthorizationWindowError):
                await service.index(self.source, meeting_id=self.meeting, owner_id=self.owner,
                                    embedding_deadline_seconds=remaining)
        prepare.assert_not_awaited()

    async def test_a_fast_embedding_inside_the_window_indexes_normally(self) -> None:
        batch = SimpleNamespace(records=[object()], is_empty=False)
        service = self._service(AsyncMock(return_value=batch))
        check = AsyncMock(return_value=True)
        result = await service.index(self.source, meeting_id=self.meeting, owner_id=self.owner,
                                     source_eligibility_check=check, embedding_deadline_seconds=30)
        self.assertEqual((result.status, result.chunk_count), ("indexed", 1))
        service._repository.upsert_transcript_batch.assert_awaited_once()
        self.assertEqual(check.await_count, 3)  # pre-embed, post-embed, post-write: all still enforced

    async def test_time_spent_before_embedding_counts_against_the_window(self) -> None:
        async def slow_check():
            await asyncio.sleep(0.3)  # the pre-embedding source check is an HTTP call
            return True
        prepare = AsyncMock()
        service = self._service(prepare)
        with self.assertRaises(self.errors.IndexingAuthorizationWindowError):
            await service.index(self.source, meeting_id=self.meeting, owner_id=self.owner,
                                source_eligibility_check=slow_check, embedding_deadline_seconds=0.2)
        prepare.assert_not_awaited()  # the 0.2 s window was already spent by the check

    async def test_a_post_write_check_that_cannot_run_removes_the_unverified_vectors(self) -> None:
        batch = SimpleNamespace(records=[object()], is_empty=False)
        service = self._service(AsyncMock(return_value=batch))
        check = AsyncMock(side_effect=[True, True, RuntimeError("authorization expired")])
        with self.assertRaises(self.errors.SemanticSearchUnavailableError):
            await service.index(self.source, meeting_id=self.meeting, owner_id=self.owner,
                                source_eligibility_check=check, embedding_deadline_seconds=30)
        service._repository.upsert_transcript_batch.assert_awaited_once()
        service._repository.delete_transcript.assert_awaited_once()  # nothing unverified stays queryable

    async def test_a_failing_cleanup_never_masks_the_original_failure(self) -> None:
        batch = SimpleNamespace(records=[object()], is_empty=False)
        service = self._service(AsyncMock(return_value=batch))
        service._repository.delete_transcript = AsyncMock(side_effect=RuntimeError("qdrant down"))
        check = AsyncMock(side_effect=[True, True, RuntimeError("expired")])
        with self.assertRaises(self.errors.SemanticSearchUnavailableError):
            await service.index(self.source, meeting_id=self.meeting, owner_id=self.owner,
                                source_eligibility_check=check)

    async def test_no_deadline_keeps_the_previous_behavior(self) -> None:
        batch = SimpleNamespace(records=[], is_empty=True)
        service = self._service(AsyncMock(return_value=batch))
        result = await service.index(self.source, meeting_id=self.meeting, owner_id=self.owner)
        self.assertEqual(result.status, "empty")

    async def test_ordinary_embedding_failures_are_still_sanitized_unavailable(self) -> None:
        service = self._service(AsyncMock(side_effect=RuntimeError("secret detail")))
        with self.assertRaises(self.errors.SemanticSearchUnavailableError) as raised:
            await service.index(self.source, meeting_id=self.meeting, owner_id=self.owner, embedding_deadline_seconds=30)
        self.assertNotIn("secret", str(raised.exception))

    async def test_a_revision_that_changes_after_embedding_is_still_rejected_and_cleaned(self) -> None:
        batch = SimpleNamespace(records=[object()], is_empty=False)
        service = self._service(AsyncMock(return_value=batch))
        check = AsyncMock(side_effect=[True, True, False])  # superseded after the write
        from shared.exceptions.common import ValidationError
        with self.assertRaises(ValidationError):
            await service.index(self.source, meeting_id=self.meeting, owner_id=self.owner,
                                source_eligibility_check=check, embedding_deadline_seconds=30)
        service._repository.delete_transcript.assert_awaited_once()  # stale vectors removed


if __name__ == "__main__":
    unittest.main()
