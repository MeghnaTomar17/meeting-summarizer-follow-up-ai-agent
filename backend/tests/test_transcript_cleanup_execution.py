"""Mock-only authenticated cleanup publication and execution tests."""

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
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import SecretStr


BACKEND = Path(__file__).resolve().parents[1]
OWNER_ID = UUID("10000000-0000-0000-0000-000000000001")
MEETING_ID = UUID("30000000-0000-0000-0000-000000000003")
TRANSCRIPT_ID = UUID("40000000-0000-0000-0000-000000000004")


async def _immediate_to_thread(function, *args, **kwargs):
    return function(*args, **kwargs)


def _drive(coro):
    try:
        return coro.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("Mocked cleanup operation unexpectedly suspended.")


def _load_service(service: str, module: str):
    root = BACKEND / service
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
        elif service == "search-service" and name.split(".", 1)[0] in {
            "chunking", "embeddings", "indexing", "retrieval", "vectorstore"
        }:
            del sys.modules[name]
        elif service == "worker-service" and (name == "jobs" or name.startswith("jobs.")):
            del sys.modules[name]
    for candidate in ("gateway-service", "meeting-service", "ai-service", "search-service", "worker-service"):
        path = str(BACKEND / candidate)
        while path in sys.path:
            sys.path.remove(path)
    for path in (str(root), str(BACKEND)):
        while path in sys.path:
            sys.path.remove(path)
    sys.path[:0] = [str(root), str(BACKEND)]
    return importlib.import_module(module)


class TranscriptCleanupExecutionTests(unittest.TestCase):
    def setUp(self):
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
        from shared.schemas.transcript_index_cleanup_job import (
            TRANSCRIPT_CLEANUP_GENERATION,
            TranscriptIndexCleanupEnvelope,
        )

        self.envelope_type = TranscriptIndexCleanupEnvelope
        self.generation = TRANSCRIPT_CLEANUP_GENERATION
        self.envelope = TranscriptIndexCleanupEnvelope.for_revision(
            owner_id=OWNER_ID,
            meeting_id=MEETING_ID,
            transcript_id=TRANSCRIPT_ID,
            cleanup_generation=self.generation,
        )

    def test_cleanup_authorization_binds_persisted_owner_and_every_scope_claim(self):
        security = importlib.import_module(
            "shared.security.transcript_index_cleanup_authorization"
        )
        token = security.issue_transcript_index_cleanup_authorization(
            self.envelope, OWNER_ID, private_key=self.private_key
        )
        self.assertEqual(
            security.verify_transcript_index_cleanup_authorization(
                token, self.envelope, public_key=self.public_key
            ),
            OWNER_ID,
        )
        for changed in (
            self.envelope.model_copy(update={"event_id": uuid4()}),
            self.envelope.model_copy(update={"job_id": uuid4()}),
            self.envelope.model_copy(update={"meeting_id": uuid4()}),
            self.envelope.model_copy(update={"transcript_id": uuid4()}),
            self.envelope.model_copy(update={"reason": "meeting_deleted", "transcript_id": None}),
            self.envelope.model_copy(update={"cleanup_generation": "other"}),
        ):
            with self.subTest(changed=changed), self.assertRaises(
                security.TranscriptIndexCleanupAuthorizationError
            ):
                security.verify_transcript_index_cleanup_authorization(
                    token, changed, public_key=self.public_key
                )
        indexing_schema = importlib.import_module(
            "shared.schemas.transcript_indexing_job"
        )
        indexing_auth = importlib.import_module(
            "shared.security.transcript_indexing_authorization"
        )
        indexing_envelope = indexing_schema.TranscriptIndexingJobEnvelope(
            event_id=self.envelope.event_id,
            job_id=self.envelope.job_id,
            meeting_id=self.envelope.meeting_id,
            transcript_id=TRANSCRIPT_ID,
            embedding_generation=indexing_schema.TRANSCRIPT_INDEX_GENERATION,
        )
        indexing_token = indexing_auth.issue_transcript_indexing_authorization(
            indexing_envelope, OWNER_ID, private_key=self.private_key
        )
        with self.assertRaises(security.TranscriptIndexCleanupAuthorizationError):
            security.verify_transcript_index_cleanup_authorization(
                indexing_token, self.envelope, public_key=self.public_key
            )

    def test_ai_publisher_uses_cleanup_task_and_stable_event_and_job_ids(self):
        module = _load_service("ai-service", "app.celery_submission")
        sender = MagicMock()
        sender.send_task.return_value = SimpleNamespace(id=str(self.envelope.job_id))
        publisher = module.CeleryJobSubmissionPort(sender, signing_key=self.private_key)
        payload = self.envelope.model_dump(mode="json")
        with patch.object(asyncio, "to_thread", new=_immediate_to_thread):
            for _ in range(2):
                _drive(publisher.publish_transcript_cleanup_outbox_event(
                    event_id=self.envelope.event_id,
                    owner_id=OWNER_ID,
                    job_id=self.envelope.job_id,
                    event_type="transcript.index.cleanup.requested.v1",
                    payload=payload,
                ))
        self.assertEqual(sender.send_task.call_count, 2)
        auth = importlib.import_module(
            "shared.security.transcript_index_cleanup_authorization"
        )
        for call in sender.send_task.call_args_list:
            self.assertEqual(call.args[0], "mannerai.cleanup_transcript_index_job")
            self.assertEqual(call.kwargs["task_id"], str(self.envelope.job_id))
            self.assertEqual(call.kwargs["headers"]["outbox_event_id"], str(self.envelope.event_id))
            message = call.kwargs["args"][0]
            self.assertNotIn("transcript", message["envelope"])
            self.assertNotIn("owner_id", message["envelope"])
            self.assertEqual(
                auth.verify_transcript_index_cleanup_authorization(
                    message["authorization"], self.envelope, public_key=self.public_key
                ),
                OWNER_ID,
            )

    def test_ai_cleanup_endpoint_requires_valid_meeting_service_principal_and_typed_request(self):
        from fastapi.security import HTTPAuthorizationCredentials
        from shared.exceptions.common import UnauthorizedError
        from shared.security.service_principal import create_service_principal

        routes = _load_service("ai-service", "app.routes")
        auth = importlib.import_module("app.auth")
        settings_type = importlib.import_module("app.config.settings").AISettings
        settings = settings_type(
            _env_file=None,
            outbox_publication_auth_public_key=self.public_key,
        )
        publisher = SimpleNamespace(
            publish_transcript_cleanup_outbox_event=AsyncMock()
        )
        payload_type = importlib.import_module(
            "shared.schemas.outbox_publication"
        ).TranscriptCleanupOutboxPublicationRequest
        request = payload_type(
            event_id=self.envelope.event_id,
            owner_id=OWNER_ID,
            job_id=self.envelope.job_id,
            event_type="transcript.index.cleanup.requested.v1",
            payload=self.envelope,
        )
        with self.assertRaises(UnauthorizedError):
            _drive(auth.get_authenticated_outbox_publisher(None, settings))
        token = create_service_principal(
            "meeting-service",
            private_key=self.private_key,
            issuer="meeting-service",
            audience="ai-service:outbox-publication",
            expires_seconds=60,
        )
        service_id = _drive(auth.get_authenticated_outbox_publisher(
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), settings
        ))
        receipt = _drive(routes.publish_transcript_cleanup_outbox_event(
            request, service_id=service_id, publisher=publisher
        ))
        self.assertEqual(receipt.event_id, self.envelope.event_id)
        publisher.publish_transcript_cleanup_outbox_event.assert_awaited_once()
        with self.assertRaises(Exception):
            payload_type(
                event_id=self.envelope.event_id,
                owner_id=OWNER_ID,
                job_id=uuid4(),
                event_type="transcript.index.cleanup.requested.v1",
                payload=self.envelope,
            )

    def test_cleanup_worker_rejects_invalid_signature_before_runtime(self):
        worker = _load_service("worker-service", "jobs.transcript_cleanup_task")
        runtime = MagicMock()
        runtime.verification_key = self.public_key
        worker.configure_transcript_cleanup_runtime(runtime)
        message = {"envelope": self.envelope.model_dump(mode="json"), "authorization": "invalid"}
        with self.assertRaisesRegex(ValueError, "authorization is invalid"):
            worker.execute_transcript_cleanup_job(message)
        runtime.execute.assert_not_called()
        worker.configure_transcript_cleanup_runtime(None)

    def test_cleanup_worker_invokes_runtime_once_for_valid_signed_message(self):
        auth = importlib.import_module(
            "shared.security.transcript_index_cleanup_authorization"
        )
        worker = _load_service("worker-service", "jobs.transcript_cleanup_task")
        runtime = MagicMock()
        runtime.verification_key = self.public_key

        async def execute(envelope, owner_id, token):
            self.assertEqual(envelope, self.envelope)
            self.assertEqual(owner_id, OWNER_ID)
            return {"job_id": str(envelope.job_id), "outcome": "completed"}

        runtime.execute = execute
        worker.configure_transcript_cleanup_runtime(runtime)
        token = auth.issue_transcript_index_cleanup_authorization(
            self.envelope, OWNER_ID, private_key=self.private_key
        )
        with patch.object(worker.asyncio, "run", side_effect=_drive):
            result = worker.execute_transcript_cleanup_job({
                "envelope": self.envelope.model_dump(mode="json"),
                "authorization": token,
            })
        self.assertEqual(result["outcome"], "completed")
        worker.configure_transcript_cleanup_runtime(None)

    def test_cleanup_task_is_discoverable_by_existing_worker_celery_app(self):
        module = _load_service("worker-service", "worker_queue.celery_app")
        self.assertIn("jobs.transcript_cleanup_task", module.celery_app.conf.include)
        task_module = importlib.import_module("jobs.transcript_cleanup_task")
        self.assertEqual(
            task_module.cleanup_transcript_index_job.name,
            "mannerai.cleanup_transcript_index_job",
        )

    def test_meeting_adapter_uses_authenticated_dedicated_cleanup_endpoint(self):
        module = _load_service(
            "meeting-service", "app.services.ai_outbox_publication_client"
        )
        settings_type = importlib.import_module("app.config.settings").MeetingSettings
        settings = settings_type(
            _env_file=None,
            outbox_publication_auth_private_key=SecretStr(self.private_key),
            ai_service_url="http://ai.test",
        )
        requests = []

        class Response:
            status_code = 202
            def json(self):
                return {
                    "event_id": str(self_outer.envelope.event_id),
                    "job_id": str(self_outer.envelope.job_id),
                }

        class Client:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
            async def __aenter__(self): return self
            async def __aexit__(self, *_): return False
            async def post(self, path, *, json, headers):
                requests.append((path, json, headers))
                return Response()

        self_outer = self
        publisher = module.AIOutboxPublicationClient(settings, request_id="request-cleanup")
        with patch.object(module.httpx, "AsyncClient", Client):
            _drive(publisher.publish_outbox_event(
                event_id=self.envelope.event_id,
                owner_id=OWNER_ID,
                job_id=self.envelope.job_id,
                event_type="transcript.index.cleanup.requested.v1",
                payload=self.envelope.model_dump(mode="json"),
            ))
        self.assertEqual(len(requests), 1)
        path, body, headers = requests[0]
        self.assertEqual(path, "/internal/jobs/cleanup-outbox-events")
        self.assertEqual(body["event_id"], str(self.envelope.event_id))
        self.assertEqual(body["job_id"], str(self.envelope.job_id))
        self.assertNotIn("transcript", body["payload"])
        self.assertNotIn("owner_id", body["payload"])
        self.assertEqual(headers["X-Request-ID"], "request-cleanup")
        self.assertTrue(headers["Authorization"].startswith("Bearer "))

    def test_search_cleanup_route_uses_only_exact_signed_owner_scope(self):
        auth = importlib.import_module(
            "shared.security.transcript_index_cleanup_authorization"
        )
        route_module = _load_service("search-service", "app.routes.search")
        route = route_module.execute_transcript_cleanup_job
        settings = importlib.import_module("app.config.settings").SearchSettings(
            _env_file=None,
            background_job_verification_public_key=SecretStr(self.public_key),
        )
        repository = SimpleNamespace(
            initialize_collection=AsyncMock(),
            delete_meeting=AsyncMock(),
            delete_transcript=AsyncMock(),
            aclose=AsyncMock(),
        )
        request = importlib.import_module(
            "shared.schemas.transcript_index_cleanup_job"
        ).TranscriptIndexCleanupExecutionRequest(envelope=self.envelope)
        token = auth.issue_transcript_index_cleanup_authorization(
            self.envelope, OWNER_ID, private_key=self.private_key
        )
        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        result = _drive(route(request, credentials, settings, repository))
        repository.initialize_collection.assert_awaited_once()
        repository.delete_transcript.assert_awaited_once_with(
            owner_id=OWNER_ID,
            meeting_id=MEETING_ID,
            transcript_id=TRANSCRIPT_ID,
        )
        repository.delete_meeting.assert_not_awaited()
        self.assertEqual(result.job_id, self.envelope.job_id)

    def test_search_route_rejects_wrong_purpose_and_wrong_collection_without_delete(self):
        auth = importlib.import_module(
            "shared.security.transcript_index_cleanup_authorization"
        )
        route_module = _load_service("search-service", "app.routes.search")
        route = route_module.execute_transcript_cleanup_job
        settings = importlib.import_module("app.config.settings").SearchSettings(
            _env_file=None,
            background_job_verification_public_key=SecretStr(self.public_key),
        )
        settings.qdrant_collection_name = "meeting_chunks"
        repository = SimpleNamespace(
            initialize_collection=AsyncMock(),
            delete_meeting=AsyncMock(),
            delete_transcript=AsyncMock(),
            aclose=AsyncMock(),
        )
        request = importlib.import_module(
            "shared.schemas.transcript_index_cleanup_job"
        ).TranscriptIndexCleanupExecutionRequest(envelope=self.envelope)
        # A real token for another purpose must not authorize cleanup.
        indexing_schema = importlib.import_module(
            "shared.schemas.transcript_indexing_job"
        )
        indexing_auth = importlib.import_module(
            "shared.security.transcript_indexing_authorization"
        )
        indexing_envelope = indexing_schema.TranscriptIndexingJobEnvelope(
            event_id=self.envelope.event_id,
            job_id=self.envelope.job_id,
            meeting_id=self.envelope.meeting_id,
            transcript_id=TRANSCRIPT_ID,
            embedding_generation=indexing_schema.TRANSCRIPT_INDEX_GENERATION,
        )
        wrong_purpose = indexing_auth.issue_transcript_indexing_authorization(
            indexing_envelope, OWNER_ID, private_key=self.private_key
        )
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=wrong_purpose
        )
        with self.assertRaises(Exception):
            _drive(route(request, credentials, settings, repository))
        valid_cleanup_token = auth.issue_transcript_index_cleanup_authorization(
            self.envelope, OWNER_ID, private_key=self.private_key
        )
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=valid_cleanup_token
        )
        with self.assertRaises(Exception):
            _drive(route(request, credentials, settings, repository))
        repository.delete_meeting.assert_not_awaited()
        repository.delete_transcript.assert_not_awaited()

    def test_search_route_meeting_deletion_is_exact_and_owner_comes_from_signature(self):
        auth = importlib.import_module(
            "shared.security.transcript_index_cleanup_authorization"
        )
        route = _load_service("search-service", "app.routes.search").execute_transcript_cleanup_job
        settings = importlib.import_module("app.config.settings").SearchSettings(
            _env_file=None,
            background_job_verification_public_key=SecretStr(self.public_key),
        )
        envelope = self.envelope_type.for_meeting(
            owner_id=OWNER_ID,
            meeting_id=MEETING_ID,
            cleanup_generation=self.generation,
        )
        request = importlib.import_module(
            "shared.schemas.transcript_index_cleanup_job"
        ).TranscriptIndexCleanupExecutionRequest(envelope=envelope)
        token = auth.issue_transcript_index_cleanup_authorization(
            envelope, OWNER_ID, private_key=self.private_key
        )
        repository = SimpleNamespace(
            initialize_collection=AsyncMock(),
            delete_meeting=AsyncMock(),
            delete_transcript=AsyncMock(),
            aclose=AsyncMock(),
        )
        result = _drive(route(
            request,
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
            settings,
            repository,
        ))
        repository.delete_meeting.assert_awaited_once_with(
            owner_id=OWNER_ID, meeting_id=MEETING_ID
        )
        repository.delete_transcript.assert_not_awaited()
        self.assertIsNone(result.transcript_id)

    def test_meeting_repository_resolves_owner_from_persisted_cleanup_job(self):
        module = _load_service(
            "meeting-service", "app.repositories.transcript_index_cleanup_job_repository"
        )
        now = datetime.now(timezone.utc)
        envelope = self.envelope
        event = SimpleNamespace(
            payload=envelope.model_dump(mode="json"),
            owner_id=OWNER_ID,
        )
        record = SimpleNamespace(
            job_id=envelope.job_id,
            owner_id=OWNER_ID,
            meeting_id=MEETING_ID,
            transcript_id=TRANSCRIPT_ID,
            reason=envelope.reason.value,
            cleanup_generation=envelope.cleanup_generation,
            schema_version=envelope.schema_version,
            status="pending",
        )
        meeting = SimpleNamespace(created_by=OWNER_ID, deleted_at=None)
        source = SimpleNamespace(revision_number=1)
        session = MagicMock()
        session.scalar = AsyncMock(side_effect=[event, record, meeting, source, 2])
        repository = module.TranscriptIndexCleanupJobRepository(session)
        owner_id, resolved = _drive(repository.resolve_publication_identity(
            event_id=envelope.event_id,
            job_id=envelope.job_id,
            lease_token=uuid4(),
            now=now,
        ))
        self.assertEqual(owner_id, record.owner_id)
        self.assertEqual(resolved, envelope)

    def test_worker_runtime_retries_timeout_after_possible_search_deletion(self):
        runtime_module = _load_service(
            "worker-service", "jobs.transcript_cleanup_runtime"
        )
        runtime_type = runtime_module.TranscriptCleanupWorkerRuntime
        calls = []
        now = datetime.now(timezone.utc)
        record = SimpleNamespace(job_id=self.envelope.job_id, attempt_count=1, max_attempts=3)
        claim = SimpleNamespace(record=record, lease_token=uuid4())

        class Transaction:
            async def __aenter__(self): return None
            async def __aexit__(self, *_): return False

        class Session:
            def begin(self): return Transaction()
            async def __aenter__(self): return self
            async def __aexit__(self, *_): calls.append("session_closed"); return False

        class Engine:
            async def dispose(self): calls.append("engine_disposed")

        class Repository:
            async def claim(self, **kwargs): calls.append("claim"); return claim
            async def fail(self, **kwargs): calls.append(("fail", kwargs["retryable"])); return True
            async def complete(self, **kwargs): calls.append("complete"); return True

        class Client:
            async def __aenter__(self): return self
            async def __aexit__(self, *_): return False
            async def post(self, *args, **kwargs):
                calls.append("search_called")
                import httpx
                raise httpx.ReadTimeout("fixture timeout")

        class Factory:
            def __call__(self): return Session()

        class ClientFactory:
            def __call__(self, **kwargs): return Client()

        runtime = runtime_type(
            SimpleNamespace(
                database_url="postgresql+asyncpg://unused/test",
                database_echo=False,
                search_service_url="http://search.test",
                background_job_verification_public_key=SecretStr(self.public_key),
            ),
            repository_factory=lambda _: Repository(),
            client_factory=ClientFactory(),
            engine_factory=lambda *args, **kwargs: Engine(),
            session_factory_factory=lambda _: Factory(),
            clock=lambda: now,
        )
        result = _drive(runtime.execute(self.envelope, OWNER_ID, "signed-cleanup-token"))
        self.assertEqual(result["outcome"], "deferred")
        self.assertIn(("fail", True), calls)
        self.assertNotIn("complete", calls)
        self.assertIn("engine_disposed", calls)

    def test_worker_runtime_completes_only_after_search_returns_matching_receipt(self):
        runtime_type = _load_service(
            "worker-service", "jobs.transcript_cleanup_runtime"
        ).TranscriptCleanupWorkerRuntime
        calls = []
        now = datetime.now(timezone.utc)
        record = SimpleNamespace(job_id=self.envelope.job_id, attempt_count=1, max_attempts=3)
        claim = SimpleNamespace(record=record, lease_token=uuid4())

        class Transaction:
            async def __aenter__(self): return None
            async def __aexit__(self, *_): return False

        class Session:
            def begin(self): return Transaction()
            async def __aenter__(self): return self
            async def __aexit__(self, *_): return False

        class Engine:
            async def dispose(self): calls.append("dispose")

        class Repository:
            async def claim(self, **kwargs):
                calls.append(("claim", kwargs["owner_id"]))
                return claim
            async def complete(self, **kwargs):
                calls.append("complete")
                return True
            async def fail(self, **kwargs):
                calls.append("fail")
                return True

        class Client:
            async def __aenter__(self): return self
            async def __aexit__(self, *_): return False
            async def post(self, path, *, json, headers):
                calls.append(("search", path, json, headers))
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "event_id": str(self_outer.envelope.event_id),
                        "job_id": str(self_outer.envelope.job_id),
                        "meeting_id": str(self_outer.envelope.meeting_id),
                        "transcript_id": str(self_outer.envelope.transcript_id),
                        "reason": self_outer.envelope.reason.value,
                        "status": "deleted",
                    },
                )

        class SessionFactory:
            def __call__(self): return Session()

        class ClientFactory:
            def __call__(self, **kwargs): return Client()

        self_outer = self
        runtime = runtime_type(
            SimpleNamespace(
                database_url="postgresql+asyncpg://unused/test",
                database_echo=False,
                search_service_url="http://search.test",
                background_job_verification_public_key=SecretStr(self.public_key),
            ),
            repository_factory=lambda _: Repository(),
            client_factory=ClientFactory(),
            engine_factory=lambda *args, **kwargs: Engine(),
            session_factory_factory=lambda _: SessionFactory(),
            clock=lambda: now,
        )
        result = _drive(runtime.execute(self.envelope, OWNER_ID, "signed-token"))
        self.assertEqual(result["outcome"], "completed")
        search_index = next(i for i, item in enumerate(calls) if isinstance(item, tuple) and item[0] == "search")
        self.assertGreater(calls.index("complete"), search_index)
        search_call = calls[search_index]
        self.assertNotIn("owner_id", search_call[2]["envelope"])
        self.assertEqual(search_call[3]["Authorization"], "Bearer signed-token")
        self.assertIn("dispose", calls)


if __name__ == "__main__":
    unittest.main()
