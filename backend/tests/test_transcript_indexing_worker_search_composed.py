"""Composed Worker-to-Search indexing path with an in-memory vector store."""

from __future__ import annotations

import importlib
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwt
from pydantic import SecretStr

BACKEND = Path(__file__).resolve().parents[1]
SEARCH_ROOT = BACKEND / "search-service"
WORKER_ROOT = BACKEND / "worker-service"


class InMemoryQdrant:
    def __init__(self):
        self.collection = None
        self.points = {}
        self.calls = []
        self.timeline = []

    async def collection_exists(self, collection_name):
        return self.collection == collection_name

    async def create_collection(self, *, collection_name, vectors_config):
        self.collection = collection_name
        self.vectors_config = vectors_config
        self.calls.append("create_collection")

    async def get_collection(self, collection_name):
        raise AssertionError("The test collection should be created once.")

    async def scroll(self, collection_name, **kwargs):
        transcript_id = kwargs["scroll_filter"].must[0].match.value
        return [
            SimpleNamespace(id=point_id)
            for point_id, point in self.points.items()
            if point.payload["transcript_id"] == transcript_id
        ], None

    async def upsert(self, collection_name, *, points, wait=True):
        self.calls.append("upsert")
        self.timeline.append("qdrant_upsert")
        for point in points:
            self.points[str(point.id)] = SimpleNamespace(
                id=str(point.id), vector=list(point.vector), payload=dict(point.payload)
            )

    async def delete(self, collection_name, *, points_selector, wait=True):
        self.calls.append("delete")
        self.timeline.append("qdrant_delete")
        conditions = points_selector.filter.must
        expected = {
            condition.key: condition.match.value
            for condition in conditions
        }
        for point_id, point in list(self.points.items()):
            if all(point.payload.get(key) == value for key, value in expected.items()):
                del self.points[point_id]

    async def query_points(self, collection_name, **kwargs):
        raise AssertionError("This composed test exercises indexing only.")

    async def close(self):
        return None


class TranscriptIndexingWorkerSearchComposedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.private_key = self.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        self.public_key = self.key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()

        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
            elif name.split(".", 1)[0] in {
                "chunking", "embeddings", "indexing", "retrieval", "vectorstore"
            }:
                del sys.modules[name]
        for service in ("gateway-service", "meeting-service", "ai-service", "worker-service", "search-service"):
            root = str(BACKEND / service)
            while root in sys.path:
                sys.path.remove(root)
        sys.path[:0] = [str(SEARCH_ROOT), str(WORKER_ROOT), str(BACKEND)]

        self.search_app = importlib.import_module("app.main").app
        settings_module = importlib.import_module("app.config.settings")
        dependencies = importlib.import_module("app.dependencies")
        self.search_settings = settings_module.SearchSettings(
            _env_file=None,
            background_job_verification_public_key=SecretStr(self.public_key),
            qdrant_url="http://qdrant.invalid",
        )

        contracts = importlib.import_module("embeddings.contracts")
        identity = contracts.EmbeddingModelIdentity(
            provider="ollama",
            model=self.search_settings.embedding_model,
            dimensions=self.search_settings.embedding_dimensions,
        )

        class DeterministicEmbeddingProvider:
            def __init__(provider_self):
                provider_self.requests = []

            async def embed(provider_self, request):
                provider_self.requests.append(request)
                return contracts.EmbeddingResponse(
                    model_identity=identity,
                    vectors=[[0.125] * identity.dimensions for _ in request.texts],
                )

            async def aclose(provider_self):
                return None

        self.embedding_provider = DeterministicEmbeddingProvider()
        embeddings = importlib.import_module("embeddings.service").EmbeddingService(
            self.embedding_provider, identity
        )
        self.qdrant = InMemoryQdrant()
        repository = importlib.import_module("vectorstore.qdrant_store").QdrantVectorRepository(
            self.search_settings, client=self.qdrant
        )
        indexing_service = importlib.import_module("indexing.service").TranscriptIndexingService(
            embeddings, repository, self.search_settings
        )
        class EligibilityClient:
            def __init__(client_self):
                client_self.responses = []
                client_self.calls = 0

            async def is_current(client_self, envelope, authorization):
                client_self.calls += 1
                if envelope != self_outer.envelope or authorization != self_outer.authorization:
                    raise AssertionError("Eligibility check was not bound to the signed job.")
                return client_self.responses.pop(0) if client_self.responses else True

        self_outer = self
        self.eligibility_client = EligibilityClient()
        self.search_app.dependency_overrides[settings_module.get_settings] = lambda: self.search_settings
        self.search_app.dependency_overrides[dependencies.get_transcript_indexing_service] = lambda: indexing_service
        self.search_app.dependency_overrides[
            dependencies.get_meeting_source_eligibility_client
        ] = lambda: self.eligibility_client
        self.transport = httpx.ASGITransport(app=self.search_app, raise_app_exceptions=False)

        self.owner_id = uuid4()
        self.meeting_id = uuid4()
        self.transcript_id = uuid4()
        self.job_id = uuid4()
        self.event_id = uuid4()
        self.now = datetime(2026, 11, 11, tzinfo=timezone.utc)
        envelope_type = importlib.import_module(
            "shared.schemas.transcript_indexing_job"
        ).TranscriptIndexingJobEnvelope
        generation = importlib.import_module(
            "shared.schemas.transcript_indexing_job"
        ).TRANSCRIPT_INDEX_GENERATION
        self.envelope = envelope_type(
            event_id=self.event_id,
            job_id=self.job_id,
            meeting_id=self.meeting_id,
            transcript_id=self.transcript_id,
            embedding_generation=generation,
        )
        source_type = importlib.import_module("shared.schemas.transcript_indexing").TranscriptIndexSource
        transcript_type = importlib.import_module("shared.schemas.transcript").TranscriptInDB
        self.source = source_type(
            transcript=transcript_type(
                id=str(self.transcript_id),
                meeting_id=str(self.meeting_id),
                segments=[{"index": 0, "speaker": "fixture", "text": "approved budget"}],
                language="en",
                created_at=self.now,
                updated_at=self.now,
            ),
            organization_id=uuid4(),
        )
        issuer = importlib.import_module("shared.security.transcript_indexing_authorization")
        self.authorization = issuer.issue_transcript_indexing_authorization(
            self.envelope, self.owner_id, private_key=self.private_key
        )

    async def asyncTearDown(self):
        self.search_app.dependency_overrides.clear()

    async def test_worker_posts_authorized_persisted_source_and_completes_after_qdrant_upsert(self):
        calls = []
        record = SimpleNamespace(job_id=self.job_id, attempt_count=1, max_attempts=3)
        claim = SimpleNamespace(record=record, lease_token=uuid4())

        class Transaction:
            async def __aenter__(self):
                return None

            async def __aexit__(self, *_):
                return False

        class Session:
            def begin(self):
                return Transaction()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                calls.append("session_closed")
                return False

        class Repository:
            async def claim(self, **kwargs):
                calls.append("claimed")
                self.claim_args = kwargs
                return claim

            async def complete(self, **kwargs):
                calls.append("completed")
                self.completion_args = kwargs
                return True

            async def fail(self, **kwargs):
                calls.append("failed")
                return True

        class Engine:
            async def dispose(self):
                calls.append("engine_disposed")

        class SourceProvider:
            async def get_source(self, envelope, owner_id):
                calls.append("trusted_source_read")
                if (envelope, owner_id) != (self_outer.envelope, self_outer.owner_id):
                    raise AssertionError("Worker source identity was not the verified owner and envelope.")
                return self_outer.source

        self_outer = self
        self.qdrant.timeline = calls
        from jobs.transcript_indexing_runtime import TranscriptIndexingWorkerRuntime

        class SearchClient:
            async def __aenter__(self):
                self.client = httpx.AsyncClient(
                    transport=self_outer.transport, base_url="http://search.test"
                )
                return self

            async def __aexit__(self, *_):
                await self.client.aclose()

            async def post(self, *args, **kwargs):
                response = await self.client.post(*args, **kwargs)
                calls.append(("search_response", response.status_code, response.text))
                return response

        runtime = TranscriptIndexingWorkerRuntime(
            SimpleNamespace(
                database_url="postgresql+asyncpg://never-used",
                database_echo=False,
                search_service_url="http://search.test",
                background_job_verification_public_key=SecretStr(self.public_key),
            ),
            repository_factory=lambda _session: Repository(),
            source_provider_factory=lambda _settings: SourceProvider(),
            client_factory=lambda **_kwargs: SearchClient(),
            engine_factory=lambda *_args, **_kwargs: Engine(),
            session_factory_factory=lambda _engine: Session,
            clock=lambda: self.now,
        )

        result = await runtime.execute(self.envelope, self.owner_id, self.authorization)

        self.assertEqual(result["outcome"], "completed", repr(calls))
        self.assertEqual(self.qdrant.collection, "meeting_chunks_qwen3_v1")
        self.assertEqual(self.qdrant.calls, ["create_collection", "upsert"])
        self.assertEqual(len(self.qdrant.points), 1)
        point = next(iter(self.qdrant.points.values()))
        self.assertEqual(point.payload["meeting_id"], str(self.meeting_id))
        self.assertEqual(point.payload["transcript_id"], str(self.transcript_id))
        self.assertEqual(point.payload["owner_id"], str(self.owner_id))
        self.assertEqual(point.payload["embedding_model_digest"], self.search_settings.embedding_model_digest)
        self.assertEqual(calls.index("claimed") < calls.index("trusted_source_read"), True)
        self.assertGreater(calls.index("completed"), calls.index("qdrant_upsert"))
        self.assertNotIn("failed", calls)
        self.assertIn("engine_disposed", calls)
        self.assertEqual(self.eligibility_client.calls, 3)

    async def test_superseded_or_deleted_source_is_rejected_before_embedding(self):
        self.eligibility_client.responses = [False]
        request_type = importlib.import_module(
            "shared.schemas.transcript_indexing"
        ).TranscriptIndexingExecutionRequest
        request = request_type(envelope=self.envelope, source=self.source)
        async with httpx.AsyncClient(transport=self.transport, base_url="http://search.test") as client:
            response = await client.post(
                "/search/internal/transcript-indexing/jobs",
                json=request.model_dump(mode="json"),
                headers={"Authorization": f"Bearer {self.authorization}"},
            )

        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.eligibility_client.calls, 1)
        self.assertEqual(self.embedding_provider.requests, [])
        self.assertEqual(self.qdrant.calls, [])

    async def test_source_becoming_stale_after_embedding_is_not_upserted(self):
        self.eligibility_client.responses = [True, False]
        request_type = importlib.import_module(
            "shared.schemas.transcript_indexing"
        ).TranscriptIndexingExecutionRequest
        request = request_type(envelope=self.envelope, source=self.source)
        async with httpx.AsyncClient(transport=self.transport, base_url="http://search.test") as client:
            response = await client.post(
                "/search/internal/transcript-indexing/jobs",
                json=request.model_dump(mode="json"),
                headers={"Authorization": f"Bearer {self.authorization}"},
            )

        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.eligibility_client.calls, 2)
        self.assertEqual(len(self.embedding_provider.requests), 1)
        self.assertEqual(self.qdrant.calls, [])

    async def test_source_superseded_during_qdrant_upsert_is_deleted_after_write(self):
        self.eligibility_client.responses = [True, True, False]
        request_type = importlib.import_module(
            "shared.schemas.transcript_indexing"
        ).TranscriptIndexingExecutionRequest
        request = request_type(envelope=self.envelope, source=self.source)
        async with httpx.AsyncClient(transport=self.transport, base_url="http://search.test") as client:
            response = await client.post(
                "/search/internal/transcript-indexing/jobs",
                json=request.model_dump(mode="json"),
                headers={"Authorization": f"Bearer {self.authorization}"},
            )

        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.eligibility_client.calls, 3)
        self.assertEqual(self.qdrant.calls, ["create_collection", "upsert", "delete"])
        self.assertEqual(self.qdrant.points, {})


if __name__ == "__main__":
    unittest.main()
