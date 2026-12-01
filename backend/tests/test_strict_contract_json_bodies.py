"""Strict wire contracts must accept their own JSON when used as HTTP bodies.

FastAPI validates request bodies in Pydantic *Python* mode after ``json.loads``.
Strict models therefore rejected every JSON UUID string with HTTP 422, which
made the Meeting Service outbox dispatcher fail every publication to the AI
Service (jobs stayed "Pending / AI Queued" forever). These tests replay each
HTTP body contract through exactly that path.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from uuid import uuid4

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from shared.schemas.ai_job_envelope import AIProcessingJobEnvelope  # noqa: E402
from shared.schemas.outbox_publication import (  # noqa: E402
    OutboxPublicationRequest,
    TranscriptCleanupOutboxPublicationRequest,
    TranscriptIndexOutboxPublicationRequest,
)
from shared.schemas.transcript_index_cleanup_job import (  # noqa: E402
    TRANSCRIPT_CLEANUP_EVENT_TYPE,
    TRANSCRIPT_CLEANUP_GENERATION,
    TranscriptIndexCleanupEnvelope,
    TranscriptIndexCleanupExecutionRequest,
)
from shared.schemas.transcript_indexing_job import (  # noqa: E402
    TRANSCRIPT_INDEX_GENERATION,
    TRANSCRIPT_INDEXING_EVENT_TYPE,
    TranscriptIndexingJobEnvelope,
    transcript_indexing_event_id,
)


def _as_fastapi_body(model):
    """Return what FastAPI hands to Pydantic: parsed JSON (Python objects)."""
    return json.loads(model.model_dump_json())


class StrictContractJsonBodyTests(unittest.TestCase):
    def _assert_round_trip(self, model) -> None:
        body = _as_fastapi_body(model)
        self.assertEqual(type(model).model_validate(body), model)

    def test_ai_outbox_publication_request(self) -> None:
        job_id = uuid4()
        envelope = AIProcessingJobEnvelope(
            job_id=job_id,
            meeting_id=uuid4(),
            transcript_id=uuid4(),
            requested_operations=["summary", "tasks"],
        )
        self._assert_round_trip(envelope)
        self._assert_round_trip(
            OutboxPublicationRequest(
                event_id=uuid4(),
                owner_id=uuid4(),
                job_id=job_id,
                event_type="ai.processing.requested.v1",
                payload=envelope,
            )
        )

    def test_transcript_indexing_outbox_publication_request(self) -> None:
        job_id = uuid4()
        event_id = transcript_indexing_event_id(job_id)
        envelope = TranscriptIndexingJobEnvelope(
            event_id=event_id,
            job_id=job_id,
            meeting_id=uuid4(),
            transcript_id=uuid4(),
            embedding_generation=TRANSCRIPT_INDEX_GENERATION,
        )
        self._assert_round_trip(
            TranscriptIndexOutboxPublicationRequest(
                event_id=event_id,
                owner_id=uuid4(),
                job_id=job_id,
                event_type=TRANSCRIPT_INDEXING_EVENT_TYPE,
                payload=envelope,
            )
        )

    def test_transcript_cleanup_contracts(self) -> None:
        for envelope in (
            TranscriptIndexCleanupEnvelope.for_meeting(
                owner_id=uuid4(),
                meeting_id=uuid4(),
                cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
            ),
            TranscriptIndexCleanupEnvelope.for_revision(
                owner_id=uuid4(),
                meeting_id=uuid4(),
                transcript_id=uuid4(),
                cleanup_generation=TRANSCRIPT_CLEANUP_GENERATION,
            ),
        ):
            with self.subTest(reason=envelope.reason):
                self._assert_round_trip(envelope)
                self._assert_round_trip(TranscriptIndexCleanupExecutionRequest(envelope=envelope))
                self._assert_round_trip(
                    TranscriptCleanupOutboxPublicationRequest(
                        event_id=envelope.event_id,
                        owner_id=uuid4(),
                        job_id=envelope.job_id,
                        event_type=TRANSCRIPT_CLEANUP_EVENT_TYPE,
                        payload=envelope,
                    )
                )

    def test_contracts_stay_strict(self) -> None:
        job_id = uuid4()
        body = _as_fastapi_body(
            AIProcessingJobEnvelope(
                job_id=job_id,
                meeting_id=uuid4(),
                transcript_id=uuid4(),
                requested_operations=["summary"],
            )
        )
        for bad in (str(job_id).upper(), str(job_id).replace("-", ""), 7, None):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                AIProcessingJobEnvelope.model_validate({**body, "job_id": bad})
        with self.assertRaises(ValueError):
            AIProcessingJobEnvelope.model_validate({**body, "unexpected": "field"})


if __name__ == "__main__":
    unittest.main()
