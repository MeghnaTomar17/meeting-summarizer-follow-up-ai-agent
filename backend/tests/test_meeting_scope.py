"""Gate F: single-meeting scope, typed filters and ownership at the Gateway."""

from __future__ import annotations

import importlib
import sys
import unittest
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

BACKEND_ROOT = Path(__file__).resolve().parents[1]
GATEWAY_ROOT = BACKEND_ROOT / "gateway-service"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


def _load():
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    while str(GATEWAY_ROOT) in sys.path:
        sys.path.remove(str(GATEWAY_ROOT))
    sys.path.insert(0, str(GATEWAY_ROOT))
    return importlib.import_module("app.services.cross_meeting_evidence").CrossMeetingEvidenceService


def _structured(meeting_id):
    from shared.schemas.cross_meeting import CrossMeetingRecord, CrossMeetingStructuredData
    from shared.schemas.pagination import build_paginated_response

    empty = build_paginated_response([], page=1, page_size=100, total=0)
    meetings = build_paginated_response(
        [CrossMeetingRecord(id=meeting_id, title="Atlas", description=None, scheduled_at=NOW, created_at=NOW)],
        page=1, page_size=100, total=1)
    return CrossMeetingStructuredData(meetings=meetings, tasks=empty, decisions=empty, insights=empty)


def _chunk(meeting_id, transcript_id):
    from shared.schemas.semantic_search import SearchSourceSegment, SemanticSearchResult

    return SemanticSearchResult(
        meeting_id=meeting_id, transcript_id=transcript_id, chunk_id=uuid.uuid4(), chunk_index=0,
        text="Priya, please fix it by December 22.", language="en",
        source_segments=[SearchSourceSegment(index=0, speaker="Aarav")], score=0.9)


class MeetingScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        from shared.schemas.semantic_search import SemanticSearchResponse

        self.Service = _load()
        self.owner = uuid.uuid4()
        self.meeting, self.other = uuid.uuid4(), uuid.uuid4()
        self.transcript = uuid.uuid4()
        self.meeting_client = SimpleNamespace(
            get_meeting=AsyncMock(return_value=SimpleNamespace(id=str(self.meeting))),
            get_meeting_processing_status=AsyncMock(return_value=SimpleNamespace(status="completed", indexing_status="completed")),
            query_cross_meeting_data=AsyncMock(return_value=_structured(self.meeting)),
            validate_current_transcript_sources=AsyncMock(
                side_effect=lambda references, **_: SimpleNamespace(current=references)),
        )
        self.search_client = SimpleNamespace(search=AsyncMock(
            return_value=SemanticSearchResponse(results=[_chunk(self.meeting, self.transcript)])))
        self.ai_client = SimpleNamespace(answer=AsyncMock())
        self.service = self.Service(self.meeting_client, self.search_client, self.ai_client, clock=lambda: NOW)

    def _request(self, question="Who owns the fix?", **fields):
        from shared.schemas.cross_meeting import CrossMeetingQuestionRequest

        return CrossMeetingQuestionRequest(question=question, **fields)

    def _answer(self, citations):
        from shared.schemas.cross_meeting import CrossMeetingCitation, CrossMeetingQuestionResponse

        return CrossMeetingQuestionResponse(answer="Priya.", insufficient_evidence=False, citations=[
            CrossMeetingCitation(source_type="transcript_chunk", record_id=uuid.uuid4(), meeting_id=m) for m in citations])

    async def test_a_scoped_question_checks_ownership_then_restricts_every_retrieval_to_that_meeting(self) -> None:
        self.ai_client.answer.return_value = self._answer([self.meeting])
        await self.service.answer(self._request(meeting_id=self.meeting), user_id=self.owner, request_id="r1")
        self.meeting_client.get_meeting.assert_awaited_once_with(str(self.meeting), user_id=self.owner, request_id="r1")
        structured_query = self.meeting_client.query_cross_meeting_data.await_args.args[0]
        self.assertEqual(structured_query.meeting_id, self.meeting)
        semantic_request = self.search_client.search.await_args.args[0]
        self.assertEqual(semantic_request.meeting_ids, [self.meeting])
        generation = self.ai_client.answer.await_args.args[0]
        self.assertEqual(generation.scope_meeting_id, self.meeting)

    async def test_another_owners_meeting_is_denied_before_any_evidence_is_fetched(self) -> None:
        from shared.exceptions.common import ForbiddenError

        self.meeting_client.get_meeting.side_effect = ForbiddenError()
        with self.assertRaises(ForbiddenError):
            await self.service.answer(self._request(meeting_id=self.other), user_id=self.owner, request_id=None)
        self.meeting_client.query_cross_meeting_data.assert_not_awaited()
        self.search_client.search.assert_not_awaited()
        self.ai_client.answer.assert_not_awaited()

    async def test_a_missing_meeting_looks_the_same_and_leaks_nothing(self) -> None:
        from shared.exceptions.common import NotFoundError

        self.meeting_client.get_meeting.side_effect = NotFoundError("Meeting not found.")
        with self.assertRaises(NotFoundError) as raised:
            await self.service.answer(self._request(meeting_id=self.other), user_id=self.owner, request_id=None)
        self.assertNotIn(str(self.other), str(raised.exception))
        self.ai_client.answer.assert_not_awaited()

    async def test_a_conflicting_structured_meeting_filter_is_rejected(self) -> None:
        from shared.exceptions.common import ValidationError

        request = self._request(meeting_id=self.meeting, structured={"meeting_id": str(self.other)})
        with self.assertRaises(ValidationError):
            await self.service.answer(request, user_id=self.owner, request_id=None)
        self.meeting_client.get_meeting.assert_not_awaited()

    async def test_a_meeting_still_processing_is_not_answered_from_partial_data(self) -> None:
        for progress in (SimpleNamespace(status="running", indexing_status=None),
                         SimpleNamespace(status="completed", indexing_status="running"),
                         SimpleNamespace(status="queued", indexing_status="pending")):
            with self.subTest(status=progress.status, indexing=progress.indexing_status):
                self.meeting_client.get_meeting_processing_status.return_value = progress
                response = await self.service.answer(self._request(meeting_id=self.meeting), user_id=self.owner, request_id=None)
                self.assertTrue(response.insufficient_evidence)
                self.assertIn("still being processed", response.answer)
        self.search_client.search.assert_not_awaited()
        self.ai_client.answer.assert_not_awaited()

    async def test_a_meeting_whose_indexing_failed_says_so_instead_of_claiming_not_found(self) -> None:
        self.meeting_client.get_meeting_processing_status.return_value = SimpleNamespace(status="completed", indexing_status="failed")
        response = await self.service.answer(self._request(meeting_id=self.meeting), user_id=self.owner, request_id=None)
        self.assertTrue(response.insufficient_evidence)
        self.assertIn("could not be indexed", response.answer)
        self.assertNotIn("Not found", response.answer)
        self.search_client.search.assert_not_awaited()
        self.ai_client.answer.assert_not_awaited()

    async def test_an_answer_citing_another_meeting_is_never_returned(self) -> None:
        from shared.exceptions.common import ServiceUnavailableError

        self.ai_client.answer.return_value = self._answer([self.meeting, self.other])
        with self.assertRaises(ServiceUnavailableError):
            await self.service.answer(self._request(meeting_id=self.meeting), user_id=self.owner, request_id=None)

    async def test_search_results_outside_the_scope_fail_the_request(self) -> None:
        from shared.exceptions.common import ServiceUnavailableError
        from shared.schemas.semantic_search import SemanticSearchResponse

        self.search_client.search.return_value = SemanticSearchResponse(results=[_chunk(self.other, self.transcript)])
        with self.assertRaises(ServiceUnavailableError):
            await self.service.answer(self._request(meeting_id=self.meeting), user_id=self.owner, request_id=None)
        self.ai_client.answer.assert_not_awaited()

    async def test_stale_transcript_revisions_are_dropped_before_answering(self) -> None:
        self.meeting_client.validate_current_transcript_sources.side_effect = None
        self.meeting_client.validate_current_transcript_sources.return_value = SimpleNamespace(current=[])
        self.ai_client.answer.return_value = self._answer([self.meeting])
        await self.service.answer(self._request(meeting_id=self.meeting), user_id=self.owner, request_id=None)
        evidence = self.ai_client.answer.await_args.args[0].evidence
        self.assertEqual(evidence.semantic.results, [])

    async def test_a_transcript_replaced_while_the_answer_was_generated_discards_the_answer(self) -> None:
        calls = []

        async def validate(references, **_):
            calls.append(len(references))
            # current when the evidence was collected, replaced by the time the model finished
            return SimpleNamespace(current=references if len(calls) == 1 else [])

        self.meeting_client.validate_current_transcript_sources.side_effect = validate
        self.ai_client.answer.return_value = self._answer([self.meeting])
        response = await self.service.answer(self._request(meeting_id=self.meeting), user_id=self.owner, request_id=None)
        self.assertEqual(len(calls), 2)
        self.assertTrue(response.insufficient_evidence)
        self.assertEqual(response.citations, [])
        self.assertIn("changed while this answer was being prepared", response.answer)

    async def test_a_failing_freshness_recheck_fails_closed(self) -> None:
        from shared.exceptions.common import ServiceUnavailableError

        calls = []

        async def validate(references, **_):
            calls.append(1)
            if len(calls) > 1:
                raise RuntimeError("meeting service down")
            return SimpleNamespace(current=references)

        self.meeting_client.validate_current_transcript_sources.side_effect = validate
        self.ai_client.answer.return_value = self._answer([self.meeting])
        with self.assertRaises(ServiceUnavailableError):
            await self.service.answer(self._request(meeting_id=self.meeting), user_id=self.owner, request_id=None)

    async def test_an_unscoped_question_is_unchanged_and_never_checks_a_meeting(self) -> None:
        self.ai_client.answer.return_value = self._answer([self.meeting])
        await self.service.answer(self._request(), user_id=self.owner, request_id=None)
        self.meeting_client.get_meeting.assert_not_awaited()
        self.assertIsNone(self.meeting_client.query_cross_meeting_data.await_args.args[0].meeting_id)
        self.assertIsNone(self.search_client.search.await_args.args[0].meeting_ids)
        self.assertIsNone(self.ai_client.answer.await_args.args[0].scope_meeting_id)

    async def test_wording_becomes_typed_filters_with_an_exhaustive_page(self) -> None:
        self.ai_client.answer.return_value = self._answer([self.meeting])
        await self.service.answer(self._request("List all tasks due Dec 23"), user_id=self.owner, request_id=None)
        query = self.meeting_client.query_cross_meeting_data.await_args.args[0]
        self.assertEqual((query.due_on, query.page, query.page_size), (date(2026, 12, 23), 1, 100))
        self.assertEqual(self.ai_client.answer.await_args.args[0].due_on, date(2026, 12, 23))
        await self.service.answer(self._request("Show all unassigned items"), user_id=self.owner, request_id=None)
        query = self.meeting_client.query_cross_meeting_data.await_args.args[0]
        self.assertTrue(query.unassigned_only)
        await self.service.answer(self._request("How many open tasks are assigned to Priya?"), user_id=self.owner, request_id=None)
        query = self.meeting_client.query_cross_meeting_data.await_args.args[0]
        self.assertEqual(sorted(s.value for s in query.statuses), ["in_progress", "open"])
        self.assertEqual((query.assignee, query.page_size), ("Priya", 100))
        generation = self.ai_client.answer.await_args.args[0]
        self.assertEqual(generation.assignee, "Priya")
        self.assertEqual(sorted(s.value for s in generation.statuses), ["in_progress", "open"])
        await self.service.answer(self._request("Who owns the fix?"), user_id=self.owner, request_id=None)
        query = self.meeting_client.query_cross_meeting_data.await_args.args[0]
        self.assertEqual((query.due_on, query.unassigned_only, query.page_size), (None, False, 20))


    async def test_disjunction_and_clock_questions_keep_the_normal_retrieval_path(self) -> None:
        self.ai_client.answer.return_value = self._answer([self.meeting])
        for question in ("Which tasks are due Dec 23 or completed?", "List open tasks due Dec 23 at 17:00"):
            with self.subTest(question=question):
                await self.service.answer(self._request(question, meeting_id=self.meeting), user_id=self.owner, request_id=None)
                query = self.meeting_client.query_cross_meeting_data.await_args.args[0]
                generation = self.ai_client.answer.await_args.args[0]
                self.assertEqual((query.due_on, query.unassigned_only, query.statuses, query.assignee, query.page_size),
                                 (None, False, None, None, 20))
                self.assertEqual((generation.due_on, generation.unassigned_only, generation.statuses, generation.assignee),
                                 (None, False, None, None))
                self.assertEqual(query.meeting_id, self.meeting)
                self.assertEqual(generation.scope_meeting_id, self.meeting)
                self.assertEqual(self.search_client.search.await_args.args[0].meeting_ids, [self.meeting])


class RequestContractTests(unittest.TestCase):
    def test_the_scope_is_a_validated_uuid_and_unknown_fields_are_refused(self) -> None:
        from pydantic import ValidationError
        from shared.schemas.cross_meeting import CrossMeetingQuestionRequest

        self.assertIsNone(CrossMeetingQuestionRequest(question="q").meeting_id)
        for bad in ("not-a-uuid", 5, "' OR 1=1 --"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                CrossMeetingQuestionRequest(question="q", meeting_id=bad)
        with self.assertRaises(ValidationError):
            CrossMeetingQuestionRequest(question="q", owner_id=str(uuid.uuid4()))
        with self.assertRaises(ValidationError):
            CrossMeetingQuestionRequest(question="q", structured={"due_on": "not-a-date"})


if __name__ == "__main__":
    unittest.main()
