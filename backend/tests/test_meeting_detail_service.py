"""Unit coverage for owner-scoped detail resources."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


class MeetingDetailServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        for key in list(sys.modules):
            if key == "app" or key.startswith("app."):
                del sys.modules[key]
        while str(MEETING_ROOT) in sys.path:
            sys.path.remove(str(MEETING_ROOT))
        sys.path.insert(0, str(MEETING_ROOT))
        from app.services.meeting_service import MeetingService

        self.owner_id = uuid.uuid4()
        self.meeting_id = uuid.uuid4()
        self.session = MagicMock()
        self.meeting_repository = MagicMock()
        self.meeting_repository.latest_processing_job = AsyncMock()
        self.transcript_repository = MagicMock()
        self.transcript_repository.get_by_meeting_id = AsyncMock(return_value=None)
        self.service = MeetingService(self.session, self.meeting_repository, self.transcript_repository)
        self.service._transcript_index_job_repository.status_for_source = AsyncMock(return_value=None)
        self.service.require_owned_meeting = AsyncMock(return_value=SimpleNamespace(id=self.meeting_id))
        self.service._insight_repository.list_by_meeting_id = AsyncMock(return_value=[])

    def test_insights_require_owned_meeting_and_return_pagination(self) -> None:
        result = asyncio.run(self.service.list_meeting_insights(
            str(self.meeting_id), self.owner_id, page=1, page_size=10
        ))
        self.service.require_owned_meeting.assert_awaited_once_with(str(self.meeting_id), self.owner_id)
        self.service._insight_repository.list_by_meeting_id.assert_awaited_once_with(self.meeting_id)
        self.assertEqual(result.items, [])
        self.assertEqual(result.pagination.total, 0)

    def test_processing_status_uses_owner_filtered_latest_job_or_null(self) -> None:
        self.meeting_repository.latest_processing_job.return_value = None
        result = asyncio.run(self.service.get_processing_status(str(self.meeting_id), self.owner_id))
        self.service.require_owned_meeting.assert_awaited_once_with(str(self.meeting_id), self.owner_id)
        self.meeting_repository.latest_processing_job.assert_awaited_once_with(self.meeting_id, self.owner_id)
        self.assertIsNone(result.status)
        self.assertIsNone(result.indexing_status)

        now = datetime.now(timezone.utc)
        current_transcript_id = uuid.uuid4()
        self.transcript_repository.get_by_meeting_id.return_value = SimpleNamespace(id=current_transcript_id)
        self.meeting_repository.latest_processing_job.return_value = SimpleNamespace(
            transcript_id=current_transcript_id, status="running", updated_at=now, completed_at=None
        )
        result = asyncio.run(self.service.get_processing_status(str(self.meeting_id), self.owner_id))
        self.assertEqual(result.status, "running")
        self.assertEqual(result.updated_at, now)

        self.meeting_repository.latest_processing_job.return_value = SimpleNamespace(
            transcript_id=current_transcript_id, status="partial", updated_at=now, completed_at=now, result=None
        )
        result = asyncio.run(self.service.get_processing_status(str(self.meeting_id), self.owner_id))
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.completed_at, now)

    def test_processing_status_hides_ai_job_from_superseded_transcript(self) -> None:
        current_transcript_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        self.transcript_repository.get_by_meeting_id.return_value = SimpleNamespace(id=current_transcript_id)
        self.meeting_repository.latest_processing_job.return_value = SimpleNamespace(
            transcript_id=uuid.uuid4(), status="running", updated_at=now, completed_at=None
        )

        result = asyncio.run(self.service.get_processing_status(str(self.meeting_id), self.owner_id))

        self.assertIsNone(result.status)
        self.assertIsNone(result.updated_at)
        self.assertIsNone(result.completed_at)

    def test_processing_status_uses_owner_and_latest_transcript_for_index_state(self) -> None:
        transcript_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        self.transcript_repository.get_by_meeting_id.return_value = SimpleNamespace(id=transcript_id)
        self.service._transcript_index_job_repository.status_for_source.return_value = SimpleNamespace(
            status="failed", updated_at=now, completed_at=now
        )

        result = asyncio.run(self.service.get_processing_status(str(self.meeting_id), self.owner_id))

        self.transcript_repository.get_by_meeting_id.assert_awaited_once_with(self.meeting_id)
        self.service._transcript_index_job_repository.status_for_source.assert_awaited_once_with(
            owner_id=self.owner_id, meeting_id=self.meeting_id, transcript_id=transcript_id
        )
        self.assertEqual(result.indexing_status, "failed")
        self.assertEqual(result.indexing_updated_at, now)
        self.assertEqual(result.indexing_completed_at, now)


if __name__ == "__main__":
    unittest.main()
