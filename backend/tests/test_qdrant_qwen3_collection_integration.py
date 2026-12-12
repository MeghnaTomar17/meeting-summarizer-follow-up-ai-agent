"""Opt-in live Qdrant checks for the versioned Qwen collection lifecycle."""

from __future__ import annotations

import importlib
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import SecretStr
from qdrant_client import models
from backend.tests.integration_target_safety import (
    assert_qdrant_collection_isolated,
    validate_qdrant_target,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]
SEARCH_ROOT = BACKEND_ROOT / "search-service"
RUN_QDRANT_QWEN3_INTEGRATION = (
    os.getenv("RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION") == "1"
)


def _prepare_search_imports() -> None:
    for module_name in list(sys.modules):
        if module_name == "app" or module_name.startswith("app."):
            del sys.modules[module_name]
        elif module_name.split(".", 1)[0] in {
            "chunking", "embeddings", "indexing", "vectorstore"
        }:
            del sys.modules[module_name]
    for service in ("gateway-service", "meeting-service", "ai-service", "search-service"):
        root = str(BACKEND_ROOT / service)
        while root in sys.path:
            sys.path.remove(root)
    sys.path[:0] = [str(SEARCH_ROOT), str(BACKEND_ROOT)]


@unittest.skipUnless(
    RUN_QDRANT_QWEN3_INTEGRATION,
    "Set RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION=1 for disposable live Qdrant checks",
)
class QdrantQwenCollectionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        _prepare_search_imports()
        settings_module = importlib.import_module("app.config.settings")
        collection = f"phase103_{uuid4().hex}_qwen3_v1"
        embedding_options = {}
        if os.getenv("RUN_OLLAMA_QDRANT_ROUNDTRIP") == "1":
            embedding_options["ollama_base_url"] = os.environ["OLLAMA_INTEGRATION_URL"]
        self.settings = settings_module.SearchSettings(
            _env_file=None,
            qdrant_url=validate_qdrant_target(
                test_url=os.getenv("QDRANT_INTEGRATION_URL"),
                application_url=os.getenv("QDRANT_URL"),
                expected_host=os.getenv("QDRANT_INTEGRATION_EXPECTED_HOST"),
                expected_port=os.getenv("QDRANT_INTEGRATION_EXPECTED_PORT"),
            )[0],
            qdrant_api_key=(
                SecretStr(os.environ["QDRANT_API_KEY"])
                if os.getenv("QDRANT_API_KEY")
                else None
            ),
            qdrant_collection_name=collection,
            embedding_provider="ollama",
            embedding_model=settings_module.OLLAMA_EMBEDDING_MODEL,
            embedding_dimensions=settings_module.OLLAMA_EMBEDDING_DIMENSIONS,
            **embedding_options,
        )
        assert_qdrant_collection_isolated(
            collection,
            os.getenv("QDRANT_COLLECTION_NAME"),
        )
        self.models = models
        self.repository_module = importlib.import_module("vectorstore.qdrant_store")
        self.repository = self.repository_module.QdrantVectorRepository(self.settings)
        self._owns_temporary_collection = False

    async def asyncTearDown(self) -> None:
        try:
            if self._owns_temporary_collection and await self.repository._client.collection_exists(
                self.settings.qdrant_collection_name
            ):
                await self.repository._client.delete_collection(
                    self.settings.qdrant_collection_name
                )
        finally:
            await self.repository.aclose()

    async def test_missing_collection_is_created_and_reinitialization_is_idempotent(self):
        await self._initialize_owned_collection()
        collection = await self.repository._client.get_collection(
            self.settings.qdrant_collection_name
        )
        vectors = collection.config.params.vectors
        self.assertEqual(vectors.size, 1024)
        self.assertEqual(vectors.distance, self.models.Distance.COSINE)

        await self.repository.initialize_collection()
        same_collection = await self.repository._client.get_collection(
            self.settings.qdrant_collection_name
        )
        self.assertEqual(
            same_collection.config.params.vectors.size,
            vectors.size,
        )

    async def test_existing_incompatible_test_collection_fails_without_recreation(self):
        await self._assert_temporary_collection_absent()
        self._track_collection_creation()
        await self.repository._client.create_collection(
            collection_name=self.settings.qdrant_collection_name,
            vectors_config=self.models.VectorParams(
                size=1536,
                distance=self.models.Distance.COSINE,
            ),
        )
        mismatch = importlib.import_module(
            "vectorstore.errors"
        ).QdrantCollectionConfigurationMismatchError
        with self.assertRaises(mismatch):
            await self.repository.initialize_collection()

        still_incompatible = await self.repository._client.get_collection(
            self.settings.qdrant_collection_name
        )
        self.assertEqual(still_incompatible.config.params.vectors.size, 1536)

    async def test_cleanup_deletes_only_the_exact_owner_meeting_or_revision_scope(self):
        """Exercise real Qdrant filtering using only this test's temporary collection."""
        await self._initialize_owned_collection()
        owner_a, owner_b = uuid4(), uuid4()
        meeting_id, other_meeting_id = uuid4(), uuid4()
        old_revision_id, current_revision_id, other_revision_id = (
            uuid4(), uuid4(), uuid4()
        )
        point_ids = {
            "old": uuid4(),
            "current": uuid4(),
            "other_meeting": uuid4(),
            "other_owner": uuid4(),
        }
        points = [
            ("old", owner_a, meeting_id, old_revision_id),
            ("current", owner_a, meeting_id, current_revision_id),
            ("other_meeting", owner_a, other_meeting_id, other_revision_id),
            # Same meeting identifier, different owner: owner filtering must hold.
            ("other_owner", owner_b, meeting_id, old_revision_id),
        ]
        await self.repository._client.upsert(
            collection_name=self.settings.qdrant_collection_name,
            points=[
                self.models.PointStruct(
                    id=str(point_ids[label]),
                    vector=[1.0] + [0.0] * 1023,
                    payload={
                        "owner_id": str(owner),
                        "meeting_id": str(meeting),
                        "transcript_id": str(transcript),
                    },
                )
                for label, owner, meeting, transcript in points
            ],
            wait=True,
        )

        async def scoped_ids(owner_id, scoped_meeting_id, transcript_id=None):
            conditions = [
                self.models.FieldCondition(
                    key="owner_id",
                    match=self.models.MatchValue(value=str(owner_id)),
                ),
                self.models.FieldCondition(
                    key="meeting_id",
                    match=self.models.MatchValue(value=str(scoped_meeting_id)),
                ),
            ]
            if transcript_id is not None:
                conditions.append(
                    self.models.FieldCondition(
                        key="transcript_id",
                        match=self.models.MatchValue(value=str(transcript_id)),
                    )
                )
            results, _ = await self.repository._client.scroll(
                collection_name=self.settings.qdrant_collection_name,
                scroll_filter=self.models.Filter(must=conditions),
                limit=20,
                with_payload=False,
                with_vectors=False,
            )
            return {str(point.id) for point in results}

        await self.repository.delete_transcript(
            owner_id=owner_a,
            meeting_id=meeting_id,
            transcript_id=old_revision_id,
        )
        # A repeated delivery after a lost acknowledgment remains harmless.
        await self.repository.delete_transcript(
            owner_id=owner_a,
            meeting_id=meeting_id,
            transcript_id=old_revision_id,
        )
        self.assertEqual(await scoped_ids(owner_a, meeting_id, old_revision_id), set())
        self.assertEqual(
            await scoped_ids(owner_a, meeting_id),
            {str(point_ids["current"])},
        )
        self.assertEqual(
            await scoped_ids(owner_b, meeting_id),
            {str(point_ids["other_owner"])},
        )

        await self.repository.delete_meeting(owner_id=owner_a, meeting_id=meeting_id)
        await self.repository.delete_meeting(owner_id=owner_a, meeting_id=meeting_id)
        self.assertEqual(await scoped_ids(owner_a, meeting_id), set())
        self.assertEqual(
            await scoped_ids(owner_a, other_meeting_id),
            {str(point_ids["other_meeting"])},
        )
        self.assertEqual(
            await scoped_ids(owner_b, meeting_id),
            {str(point_ids["other_owner"])},
        )

    @unittest.skipUnless(
        os.getenv("RUN_OLLAMA_QDRANT_ROUNDTRIP") == "1",
        "Enable the real embedding round trip with an explicit Ollama test endpoint.",
    )
    async def test_application_indexes_and_retrieves_real_qwen_embedding(self):
        from embeddings.factory import create_embedding_service
        from indexing.service import TranscriptIndexingService
        from retrieval.contracts import SearchAuthorizationScope, SemanticSearchRequest
        from retrieval.semantic_search import SemanticSearch
        from shared.schemas.transcript import TranscriptInDB
        from shared.schemas.transcript_indexing import TranscriptIndexSource

        await self._initialize_owned_collection()
        embeddings = create_embedding_service(self.settings)
        self.addAsyncCleanup(embeddings.aclose)
        indexer = TranscriptIndexingService(embeddings, self.repository, self.settings)
        search = SemanticSearch(embeddings, self.repository, self.settings)
        owner, meeting, revision = uuid4(), uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        sentence = "The team approved the lighthouse maintenance budget."
        source = TranscriptIndexSource(
            organization_id=uuid4(),
            transcript=TranscriptInDB(
                id=str(revision), meeting_id=str(meeting), language="en",
                created_at=now, updated_at=now,
                segments=[{"index": 0, "speaker": "Chair", "text": sentence}],
            ),
        )
        indexed = await indexer.index(source, meeting_id=meeting, owner_id=owner)
        self.assertEqual(indexed.chunk_count, 1)
        request = SemanticSearchRequest(query="Which budget did the team approve?")
        hits = await search.search(request, scope=SearchAuthorizationScope(owner_id=owner))
        self.assertEqual([(hit.meeting_id, hit.transcript_id) for hit in hits.results],
                         [(meeting, revision)])
        self.assertIn(sentence, hits.results[0].text)
        hidden = await search.search(request, scope=SearchAuthorizationScope(owner_id=uuid4()))
        self.assertEqual(hidden.results, [])

    async def _assert_temporary_collection_absent(self) -> None:
        if await self.repository._client.collection_exists(self.settings.qdrant_collection_name):
            self.fail("Generated Qdrant test collection already exists; refusing to use or delete it.")

    def _track_collection_creation(self) -> None:
        client = self.repository._client
        create_collection = client.create_collection

        async def create_owned_collection(*args, **kwargs):
            result = await create_collection(*args, **kwargs)
            self._owns_temporary_collection = result is True
            return result

        client.create_collection = create_owned_collection

    async def _initialize_owned_collection(self) -> None:
        await self._assert_temporary_collection_absent()
        self._track_collection_creation()
        await self.repository.initialize_collection()
        self.assertTrue(self._owns_temporary_collection,
                        "Collection creation was not acknowledged; refusing fixture writes.")


if __name__ == "__main__":
    unittest.main()
