"""Unit tests for meeting-service SQLAlchemy repositories."""

from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MEETING_ROOT = BACKEND_ROOT / "meeting-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _load_repositories():
    for key in list(sys.modules):
        if key == "app" or key.startswith("app."):
            del sys.modules[key]
    while str(MEETING_ROOT) in sys.path:
        sys.path.remove(str(MEETING_ROOT))
    sys.path.insert(0, str(MEETING_ROOT))

    meeting_module = importlib.import_module("app.repositories.meeting_repository")
    transcript_module = importlib.import_module(
        "app.repositories.transcript_repository"
    )
    return meeting_module.MeetingRepository, transcript_module.TranscriptRepository


class RepositoryTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.MeetingRepository, self.TranscriptRepository = _load_repositories()
        self.session = MagicMock(spec=AsyncSession)
        self.session.flush = AsyncMock()
        self.session.execute = AsyncMock()
        self.session.scalar = AsyncMock()

        from shared.database.models.meeting import Meeting, MeetingStatus
        from shared.database.models.transcript import Transcript

        self.Meeting = Meeting
        self.MeetingStatus = MeetingStatus
        self.Transcript = Transcript

    def _meeting(self) -> object:
        return self.Meeting(
            id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            created_by=uuid.uuid4(),
            title="Weekly sync",
            participants=[],
        )

    def _transcript(self) -> object:
        return self.Transcript(
            id=uuid.uuid4(),
            meeting_id=uuid.uuid4(),
            revision_number=1,
            segments=[],
        )

    def test_meeting_create_adds_and_flushes_without_commit(self) -> None:
        meeting = self._meeting()
        repository = self.MeetingRepository(self.session)

        result = asyncio.run(repository.create(meeting))

        self.assertIs(result, meeting)
        self.session.add.assert_called_once_with(meeting)
        self.session.flush.assert_awaited_once()
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_meeting_get_by_id_returns_entity_or_none(self) -> None:
        meeting = self._meeting()
        repository = self.MeetingRepository(self.session)
        result = MagicMock()
        result.scalar_one_or_none.return_value = meeting
        self.session.execute.return_value = result

        found = asyncio.run(repository.get_by_id(meeting.id))
        self.assertIs(found, meeting)

        result.scalar_one_or_none.return_value = None
        missing = asyncio.run(repository.get_by_id(uuid.uuid4()))
        self.assertIsNone(missing)
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_meeting_reads_hide_tombstoned_rows_unless_internal_delete_requests_them(self) -> None:
        repository = self.MeetingRepository(self.session)
        result = MagicMock()
        result.scalar_one_or_none.return_value = self._meeting()
        self.session.execute.return_value = result

        asyncio.run(repository.get_by_id(uuid.uuid4()))
        public_sql = str(self.session.execute.await_args.args[0])
        self.assertIn("meetings.deleted_at IS NULL", public_sql)

        asyncio.run(repository.get_by_id(uuid.uuid4(), include_deleted=True))
        include_deleted_sql = str(self.session.execute.await_args.args[0])
        self.assertNotIn("meetings.deleted_at IS NULL", include_deleted_sql)

    def test_current_transcript_references_exclude_tombstoned_meetings(self) -> None:
        repository = self.TranscriptRepository(self.session)
        result = MagicMock()
        result.all.return_value = []
        self.session.execute.return_value = result

        asyncio.run(
            repository.list_current_owned_references(
                uuid.uuid4(), [(uuid.uuid4(), uuid.uuid4())]
            )
        )

        sql = str(self.session.execute.await_args.args[0])
        self.assertIn("meetings.deleted_at IS NULL", sql)

    def test_meeting_list_filters_orders_and_paginates(self) -> None:
        organization_id = uuid.uuid4()
        meetings = [self._meeting(), self._meeting()]
        repository = self.MeetingRepository(self.session)
        result = MagicMock()
        result.scalars.return_value.all.return_value = meetings
        self.session.execute.return_value = result

        returned = asyncio.run(
            repository.list_by_organization(organization_id, limit=20, offset=40)
        )

        self.assertEqual(returned, meetings)
        statement = self.session.execute.await_args.args[0]
        sql = str(statement)
        self.assertIn("WHERE meetings.organization_id", sql)
        self.assertIn("ORDER BY meetings.created_at DESC, meetings.id DESC", sql)
        self.assertIn(organization_id, statement.compile().params.values())
        self.assertIn(20, statement.compile().params.values())
        self.assertIn(40, statement.compile().params.values())
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_meeting_count_filters_by_organization_without_transaction(self) -> None:
        organization_id = uuid.uuid4()
        repository = self.MeetingRepository(self.session)
        result = MagicMock()
        result.scalar_one.return_value = 42
        self.session.execute.return_value = result

        count = asyncio.run(repository.count_by_organization(organization_id))

        self.assertEqual(count, 42)
        statement = self.session.execute.await_args.args[0]
        sql = str(statement)
        self.assertIn("FROM meetings", sql)
        self.assertIn("WHERE meetings.organization_id", sql)
        self.assertIn("meetings.deleted_at IS NULL", sql)
        self.assertIn("meetings.deleted_at IS NULL", sql)
        self.assertIn(organization_id, statement.compile().params.values())
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_owned_meeting_list_scopes_owner_and_selects_latest_owned_job_status(self) -> None:
        owner_id = uuid.uuid4()
        meeting = self._meeting()
        processing_status = "completed"
        repository = self.MeetingRepository(self.session)
        rows_result = MagicMock()
        rows_result.all.return_value = [(meeting, processing_status)]
        count_result = MagicMock()
        count_result.scalar_one.return_value = 1
        self.session.execute.side_effect = [rows_result, count_result]

        rows = asyncio.run(repository.list_by_owner(owner_id, limit=20, offset=0))
        total = asyncio.run(repository.count_by_owner(owner_id))
        self.assertEqual(rows, [(meeting, processing_status)])
        self.assertEqual(total, 1)
        statement = self.session.execute.await_args_list[0].args[0]
        sql = statement.compile().string.lower()
        params = statement.compile().params.values()
        self.assertIn("meetings.created_by", sql)
        self.assertIn("processing_jobs.owner_id", sql)
        self.assertIn("processing_jobs.meeting_id = meetings.id", sql)
        self.assertIn("order by meetings.created_at desc, meetings.id desc", sql)
        self.assertIn("order by processing_jobs.created_at desc, processing_jobs.job_id desc", sql)
        self.assertIn(owner_id, params)
        self.assertIn(20, params)
        self.assertIn(0, params)

    def test_meeting_update_flushes_and_returns_supplied_entity(self) -> None:
        meeting = self._meeting()
        meeting.title = "Updated weekly sync"
        repository = self.MeetingRepository(self.session)

        updated = asyncio.run(repository.update(meeting))

        self.assertIs(updated, meeting)
        self.assertEqual(updated.title, "Updated weekly sync")
        self.session.flush.assert_awaited_once()
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_meeting_update_status_flushes_without_commit(self) -> None:
        meeting = self._meeting()
        repository = self.MeetingRepository(self.session)

        result = asyncio.run(
            repository.update_status(meeting, self.MeetingStatus.READY)
        )

        self.assertIs(result, meeting)
        self.assertEqual(meeting.status, self.MeetingStatus.READY)
        self.session.flush.assert_awaited_once()
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_transcript_create_adds_and_flushes_without_commit(self) -> None:
        transcript = self._transcript()
        repository = self.TranscriptRepository(self.session)

        result = asyncio.run(repository.create(transcript))

        self.assertIs(result, transcript)
        self.session.add.assert_called_once_with(transcript)
        self.session.flush.assert_awaited_once()
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_transcript_get_by_meeting_id_returns_entity_or_none(self) -> None:
        transcript = self._transcript()
        repository = self.TranscriptRepository(self.session)
        result = MagicMock()
        result.scalar_one_or_none.return_value = transcript
        self.session.execute.return_value = result

        found = asyncio.run(repository.get_by_meeting_id(transcript.meeting_id))
        self.assertIs(found, transcript)

        result.scalar_one_or_none.return_value = None
        missing = asyncio.run(repository.get_by_meeting_id(uuid.uuid4()))
        self.assertIsNone(missing)
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()

    def test_current_owned_transcript_reference_query_is_one_owner_scoped_batch(self) -> None:
        from sqlalchemy.dialects import postgresql

        owner_id, meeting_id, transcript_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        repository = self.TranscriptRepository(self.session)
        result = MagicMock()
        result.all.return_value = [(meeting_id, transcript_id)]
        self.session.execute.return_value = result

        found = asyncio.run(
            repository.list_current_owned_references(
                owner_id, [(meeting_id, transcript_id)]
            )
        )

        self.assertEqual(found, {(meeting_id, transcript_id)})
        self.session.execute.assert_awaited_once()
        sql = str(self.session.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
        self.assertIn("meetings.created_by", sql)
        self.assertIn("max(transcripts.revision_number)", sql)
        self.session.commit.assert_not_called()

    def test_transcript_revision_is_appended_without_mutating_previous_row(self) -> None:
        meeting = self._meeting()
        previous = self._transcript()
        previous.meeting_id = meeting.id
        original_segments = list(previous.segments)
        repository = self.TranscriptRepository(self.session)
        segments = [{"index": 0, "text": "Decide next steps."}]
        lock_result = MagicMock()
        lock_result.scalar_one_or_none.return_value = meeting.id
        self.session.execute.return_value = lock_result
        self.session.scalar.return_value = 1

        result = asyncio.run(
            repository.create_revision(
                meeting.id,
                segments=segments,
                language="en",
            )
        )

        self.assertEqual(result.meeting_id, meeting.id)
        self.assertEqual(result.revision_number, 2)
        self.assertEqual(result.segments, segments)
        self.assertEqual(result.language, "en")
        self.assertEqual(previous.segments, original_segments)
        self.assertIsNot(result, previous)
        self.assertEqual(self.session.execute.await_count, 1)
        self.assertIn("FOR UPDATE", str(self.session.execute.await_args.args[0]))
        self.session.scalar.assert_awaited_once()
        self.session.add.assert_called_once_with(result)
        self.session.flush.assert_awaited_once()
        self.session.commit.assert_not_called()
        self.session.rollback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
