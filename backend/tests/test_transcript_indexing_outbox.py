"""Mock-only typed transcript-index publication and authorization tests."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from pydantic import ValidationError

BACKEND = Path(__file__).resolve().parents[1]
AI_ROOT = BACKEND / "ai-service"
OWNER_ID = UUID("10000000-0000-0000-0000-000000000001")
MEETING_ID = UUID("30000000-0000-0000-0000-000000000003")
TRANSCRIPT_ID = UUID("40000000-0000-0000-0000-000000000004")
JOB_ID = UUID("50000000-0000-0000-0000-000000000005")
EVENT_ID = UUID("60000000-0000-0000-0000-000000000006")


async def _immediate_to_thread(function, *args, **kwargs):
    return function(*args, **kwargs)


def _drive(coro):
    try:
        return coro.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("Mocked publication unexpectedly suspended.")


def _load_ai():
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    for root in (str(AI_ROOT), str(BACKEND)):
        while root in sys.path:
            sys.path.remove(root)
    sys.path[:0] = [str(AI_ROOT), str(BACKEND)]
    return importlib.import_module("app.celery_submission").CeleryJobSubmissionPort


def _load_worker():
    worker_root = BACKEND / "worker-service"
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    for root in (str(AI_ROOT), str(BACKEND / "meeting-service"), str(worker_root), str(BACKEND)):
        while root in sys.path:
            sys.path.remove(root)
    sys.path[:0] = [str(worker_root), str(BACKEND)]
    return importlib.import_module("jobs.transcript_indexing_task")


def _load_search_route():
    search_root = BACKEND / "search-service"
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
        elif name.split(".", 1)[0] in {"chunking", "embeddings", "indexing", "retrieval", "vectorstore"}:
            del sys.modules[name]
    for service in ("gateway-service", "meeting-service", "ai-service", "search-service"):
        path = str(BACKEND / service)
        while path in sys.path:
            sys.path.remove(path)
    sys.path[:0] = [str(search_root), str(BACKEND)]
    return importlib.import_module("app.routes.search").execute_transcript_index_job


class TranscriptIndexingOutboxTests(unittest.TestCase):
    def setUp(self):
        self.port_type = _load_ai()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.private_key = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        self.public_key = key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()

    def _envelope(self):
        from shared.schemas.transcript_indexing_job import (
            TRANSCRIPT_INDEX_GENERATION,
            TranscriptIndexingJobEnvelope,
        )

        return TranscriptIndexingJobEnvelope(
            event_id=EVENT_ID,
            job_id=JOB_ID,
            meeting_id=MEETING_ID,
            transcript_id=TRANSCRIPT_ID,
            schema_version=1,
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
        )

    def test_indexing_envelope_contains_stable_ids_but_no_owner_or_transcript_body(self):
        envelope = self._envelope()
        rendered = envelope.model_dump(mode="json")
        self.assertEqual(rendered["event_id"], str(EVENT_ID))
        self.assertEqual(rendered["job_id"], str(JOB_ID))
        self.assertEqual(rendered["schema_version"], 1)
        self.assertNotIn("owner_id", rendered)
        self.assertNotIn("segments", rendered)
        self.assertNotIn("transcript", rendered)
        with self.assertRaises(ValidationError):
            type(envelope).model_validate({**rendered, "owner_id": str(OWNER_ID)})

    def test_publication_signs_owner_and_source_identity_and_preserves_delivery_ids(self):
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEXING_EVENT_TYPE
        from shared.security.transcript_indexing_authorization import (
            verify_transcript_indexing_authorization,
        )

        sender = MagicMock()
        sender.send_task.return_value = SimpleNamespace(id=str(JOB_ID))
        port = self.port_type(sender, signing_key=self.private_key)
        payload = self._envelope().model_dump(mode="json")
        with patch.object(asyncio, "to_thread", new=_immediate_to_thread):
            for _ in range(2):
                _drive(
                    port.publish_transcript_indexing_outbox_event(
                        event_id=EVENT_ID,
                        owner_id=OWNER_ID,
                        job_id=JOB_ID,
                        event_type=TRANSCRIPT_INDEXING_EVENT_TYPE,
                        payload=payload,
                    )
                )
        self.assertEqual(sender.send_task.call_count, 2)
        for call in sender.send_task.call_args_list:
            self.assertEqual(call.args[0], "mannerai.index_transcript_job")
            self.assertEqual(call.kwargs["task_id"], str(JOB_ID))
            self.assertEqual(call.kwargs["headers"]["outbox_event_id"], str(EVENT_ID))
            message = call.kwargs["args"][0]
            self.assertEqual(message["envelope"], payload)
            self.assertEqual(
                verify_transcript_indexing_authorization(
                    message["authorization"],
                    self._envelope(),
                    public_key=self.public_key,
                ),
                OWNER_ID,
            )

    def test_publisher_rejects_wrong_event_or_job_identity_without_sending(self):
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEXING_EVENT_TYPE
        from app.celery_submission import UnsupportedQueueJobError

        sender = MagicMock()
        port = self.port_type(sender, signing_key=self.private_key)
        wrong = self._envelope().model_dump(mode="json")
        wrong["event_id"] = str(uuid4())
        with self.assertRaises(UnsupportedQueueJobError):
            port._publish_transcript_indexing_outbox_event(
                event_id=EVENT_ID,
                owner_id=OWNER_ID,
                job_id=JOB_ID,
                event_type=TRANSCRIPT_INDEXING_EVENT_TYPE,
                payload=wrong,
                service_subject="meeting-service",
            )
        self.assertFalse(sender.send_task.called)

    def test_authorization_rejects_changed_event_meeting_revision_or_generation(self):
        from shared.schemas.transcript_indexing_job import TRANSCRIPT_INDEX_GENERATION
        from shared.security.transcript_indexing_authorization import (
            issue_transcript_indexing_authorization,
            verify_transcript_indexing_authorization,
            TranscriptIndexingAuthorizationError,
        )

        envelope = self._envelope()
        token = issue_transcript_indexing_authorization(
            envelope, OWNER_ID, private_key=self.private_key
        )
        for changed in (
            envelope.model_copy(update={"event_id": uuid4()}),
            envelope.model_copy(update={"meeting_id": uuid4()}),
            envelope.model_copy(update={"transcript_id": uuid4()}),
            envelope.model_copy(update={"embedding_generation": TRANSCRIPT_INDEX_GENERATION + "x"}),
        ):
            with self.assertRaises(TranscriptIndexingAuthorizationError):
                verify_transcript_indexing_authorization(
                    token, changed, public_key=self.public_key
                )
        claims = jwt.decode(token, options={"verify_signature": False})
        self.assertEqual(claims["sub"], str(OWNER_ID))
        self.assertEqual(claims["service_sub"], "meeting-service")
        self.assertEqual(claims["event_id"], str(EVENT_ID))
        self.assertEqual(claims["job_id"], str(JOB_ID))

    def test_worker_verifies_authorization_then_invokes_runtime_once(self):
        from shared.security.transcript_indexing_authorization import (
            issue_transcript_indexing_authorization,
        )

        task_module = _load_worker()
        envelope = self._envelope()
        token = issue_transcript_indexing_authorization(
            envelope, OWNER_ID, private_key=self.private_key
        )
        runtime = MagicMock()

        async def execute(actual_envelope, actual_owner, actual_token):
            self.assertEqual(actual_envelope, envelope)
            self.assertEqual(actual_owner, OWNER_ID)
            self.assertEqual(actual_token, token)
            return {"job_id": str(JOB_ID), "status": "completed", "outcome": "completed"}

        runtime.execute = execute
        runtime.verification_key = self.public_key
        task_module.configure_transcript_indexing_runtime(runtime)
        message = {"envelope": envelope.model_dump(mode="json"), "authorization": token}
        with patch.object(task_module.asyncio, "run", side_effect=_drive):
            result = task_module.execute_transcript_index_job(message)
        self.assertEqual(result["outcome"], "completed")
        task_module.configure_transcript_indexing_runtime(None)

    def test_worker_rejects_invalid_authorization_before_runtime(self):
        task_module = _load_worker()
        runtime = MagicMock()
        runtime.verification_key = self.public_key
        task_module.configure_transcript_indexing_runtime(runtime)
        message = {
            "envelope": self._envelope().model_dump(mode="json"),
            "authorization": "not-a-signed-token",
        }
        with self.assertRaisesRegex(ValueError, "authorization is invalid"):
            task_module.execute_transcript_index_job(message)
        runtime.execute.assert_not_called()
        task_module.configure_transcript_indexing_runtime(None)

    def test_search_owner_verification_accepts_only_indexing_purpose_token(self):
        from fastapi.security import HTTPAuthorizationCredentials
        from shared.security.transcript_indexing_authorization import (
            issue_transcript_indexing_authorization,
        )

        search_root = BACKEND / "search-service"
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        for root in (str(AI_ROOT), str(BACKEND / "meeting-service"), str(BACKEND / "worker-service"), str(search_root), str(BACKEND)):
            while root in sys.path:
                sys.path.remove(root)
        sys.path[:0] = [str(search_root), str(BACKEND)]
        from app.auth.dependencies import verify_indexing_owner_id
        from app.config.settings import SearchSettings

        settings = SearchSettings(
            _env_file=None,
            background_job_verification_public_key=self.public_key,
        )
        token = issue_transcript_indexing_authorization(
            self._envelope(), OWNER_ID, private_key=self.private_key
        )
        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        self.assertEqual(verify_indexing_owner_id(credentials, self._envelope(), settings), OWNER_ID)

    def test_search_execution_contract_rejects_source_identity_mismatch(self):
        from shared.schemas.transcript import TranscriptInDB
        from shared.schemas.transcript_indexing import (
            TranscriptIndexSource,
            TranscriptIndexingExecutionRequest,
        )

        now = datetime.now(timezone.utc)
        transcript = TranscriptInDB(
            meeting_id=str(MEETING_ID),
            id=str(TRANSCRIPT_ID),
            segments=[],
            language="en",
            created_at=now,
            updated_at=now,
        )
        source = TranscriptIndexSource(transcript=transcript, organization_id=uuid4())
        request = TranscriptIndexingExecutionRequest(envelope=self._envelope(), source=source)
        self.assertEqual(request.envelope.transcript_id, TRANSCRIPT_ID)
        mismatched_transcript = transcript.model_copy(update={"id": str(uuid4())})
        with self.assertRaises(ValidationError):
            TranscriptIndexingExecutionRequest(
                envelope=self._envelope(),
                source=TranscriptIndexSource(
                    transcript=mismatched_transcript,
                    organization_id=source.organization_id,
                ),
            )

    def test_internal_search_route_verifies_identity_before_indexing(self):
        from fastapi.security import HTTPAuthorizationCredentials
        from pydantic import SecretStr
        from shared.schemas.transcript import TranscriptInDB
        from shared.schemas.transcript_indexing import (
            TranscriptIndexSource,
            TranscriptIndexingExecutionRequest,
            TranscriptIndexingResult,
        )
        from shared.security.transcript_indexing_authorization import (
            issue_transcript_indexing_authorization,
        )

        route = _load_search_route()
        settings_type = importlib.import_module("app.config.settings").SearchSettings
        settings = settings_type(
            _env_file=None,
            background_job_verification_public_key=SecretStr(self.public_key),
        )
        envelope = self._envelope()
        now = datetime.now(timezone.utc)
        source = TranscriptIndexSource(
            transcript=TranscriptInDB(
                id=str(envelope.transcript_id),
                meeting_id=str(envelope.meeting_id),
                segments=[{"index": 0, "text": "fixture transcript"}],
                language="en",
                created_at=now,
                updated_at=now,
            ),
            organization_id=uuid4(),
        )
        request = TranscriptIndexingExecutionRequest(envelope=envelope, source=source)
        service = SimpleNamespace(index=AsyncMock(return_value=TranscriptIndexingResult(
            meeting_id=envelope.meeting_id,
            transcript_id=envelope.transcript_id,
            status="indexed",
            chunk_count=1,
        )))
        token = issue_transcript_indexing_authorization(
            envelope, OWNER_ID, private_key=self.private_key,
        )
        result = _drive(route(
            request,
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
            settings,
            service,
        ))

        self.assertEqual(result.meeting_id, envelope.meeting_id)
        self.assertEqual(service.index.await_args.kwargs["owner_id"], OWNER_ID)
        self.assertEqual(service.index.await_args.kwargs["meeting_id"], envelope.meeting_id)

    def test_internal_search_route_rejects_unsupported_generation_config_before_indexing(self):
        from fastapi.security import HTTPAuthorizationCredentials
        from pydantic import SecretStr
        from shared.exceptions.common import ValidationError
        from shared.schemas.transcript import TranscriptInDB
        from shared.schemas.transcript_indexing import (
            TranscriptIndexSource,
            TranscriptIndexingExecutionRequest,
        )
        from shared.schemas.transcript_indexing_job import (
            TRANSCRIPT_INDEX_COLLECTION,
            TRANSCRIPT_INDEX_DIMENSIONS,
            TRANSCRIPT_INDEX_MODEL,
            TRANSCRIPT_INDEX_MODEL_DIGEST,
        )
        from shared.security.transcript_indexing_authorization import (
            issue_transcript_indexing_authorization,
        )

        route = _load_search_route()
        envelope = self._envelope()
        now = datetime.now(timezone.utc)
        request = TranscriptIndexingExecutionRequest(
            envelope=envelope,
            source=TranscriptIndexSource(
                transcript=TranscriptInDB(
                    id=str(envelope.transcript_id),
                    meeting_id=str(envelope.meeting_id),
                    segments=[],
                    language="en",
                    created_at=now,
                    updated_at=now,
                ),
                organization_id=uuid4(),
            ),
        )
        service = SimpleNamespace(index=AsyncMock())
        token = issue_transcript_indexing_authorization(
            envelope, OWNER_ID, private_key=self.private_key,
        )
        base_settings = {
            "background_job_verification_public_key": SecretStr(self.public_key),
            "embedding_provider": "ollama",
            "embedding_model": TRANSCRIPT_INDEX_MODEL,
            "embedding_dimensions": TRANSCRIPT_INDEX_DIMENSIONS,
            "embedding_model_digest": TRANSCRIPT_INDEX_MODEL_DIGEST,
            "qdrant_collection_name": TRANSCRIPT_INDEX_COLLECTION,
        }
        for mismatch in (
            {"embedding_provider": "openai"},
            {"embedding_model": "unverified-model"},
            {"embedding_dimensions": 1536},
            {"embedding_model_digest": "sha256:" + "0" * 64},
            {"qdrant_collection_name": "meeting_chunks"},
        ):
            settings = SimpleNamespace(**{**base_settings, **mismatch})
            with self.subTest(mismatch=mismatch), self.assertRaises(ValidationError):
                _drive(route(
                    request,
                    HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
                    settings,
                    service,
                ))
        service.index.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
